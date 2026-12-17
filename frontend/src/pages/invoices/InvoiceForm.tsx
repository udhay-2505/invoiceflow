import axios from 'axios'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import {
  Controller,
  useForm,
  useWatch,
  type FieldError,
  type RegisterOptions,
} from 'react-hook-form'
import { Link } from 'react-router-dom'
import type { InvoiceInput } from '../../api/invoices'
import { errorMessage } from '../../api/client'
import { useParties } from '../../hooks/useParties'
import type {
  ApiErrorBody,
  Extraction,
  ExtractionFieldName,
  Invoice,
  InvoiceDirection,
} from '../../types/api'
import { maxLength, validateAmount, validateIsoDate } from '../../utils/validators'
import { DIRECTION_LABELS } from './format'
import { AlertTriangle } from 'lucide-react'

/** Party picker search results per query (the API allows up to 100). */
const PICKER_LIMIT = 50

type FormValues = InvoiceInput
type FieldName = keyof FormValues

const FIELDS: FieldName[] = [
  'party_id',
  'direction',
  'invoice_number',
  'invoice_date',
  'due_date',
  'currency',
  'description',
  'subtotal',
  'discount',
  'tax_amount',
  'total',
]

/** Which extracted field each form field came from (direction/description aren't extracted). */
const EXTRACTED_FROM: Partial<Record<FieldName, ExtractionFieldName>> = {
  party_id: 'party_name',
  invoice_number: 'invoice_number',
  invoice_date: 'invoice_date',
  due_date: 'due_date',
  currency: 'currency',
  subtotal: 'subtotal',
  discount: 'discount',
  tax_amount: 'tax_amount',
  total: 'total',
}

function toFormValues(invoice: Invoice): FormValues {
  return {
    party_id: invoice.party?.id ?? null,
    direction: invoice.direction,
    invoice_number: invoice.invoice_number ?? '',
    invoice_date: invoice.invoice_date ?? '',
    due_date: invoice.due_date ?? '',
    currency: invoice.currency,
    description: invoice.description,
    subtotal: invoice.subtotal ?? '',
    discount: invoice.discount ?? '',
    tax_amount: invoice.tax_amount ?? '',
    total: invoice.total ?? '',
  }
}

/** Form value -> API value for one field. */
function toApiValue<K extends FieldName>(name: K, value: FormValues[K]): InvoiceInput[K] {
  if (name === 'invoice_date' || name === 'due_date') return ((value as string) || null) as InvoiceInput[K]
  if (name === 'currency') return (value as string).trim().toUpperCase() as InvoiceInput[K]
  if (typeof value === 'string') return value.trim() as InvoiceInput[K]
  return value as InvoiceInput[K]
}

function toInput(values: FormValues): InvoiceInput {
  const out = {} as Record<FieldName, unknown>
  for (const name of FIELDS) out[name] = toApiValue(name, values[name])
  return out as unknown as InvoiceInput
}

function ErrorText({ error }: { error?: FieldError }) {
  return error ? (
    <small className="field-error" role="alert">
      {error.message}
    </small>
  ) : null
}

/** Searchable party select: type to search, then pick from the matches. */
export function PartyPicker({
  value,
  onChange,
  onBlur,
  initial,
  invalid,
}: {
  value: string | null
  onChange: (id: string | null) => void
  onBlur: () => void
  initial: Invoice['party']
  invalid: boolean
}) {
  const [search, setSearch] = useState('')
  const [term, setTerm] = useState('')
  useEffect(() => {
    const handle = setTimeout(() => setTerm(search.trim()), 250)
    return () => clearTimeout(handle)
  }, [search])
  const { data, isFetching } = useParties({ search: term || undefined, page_size: PICKER_LIMIT })
  const results = data?.data ?? []
  const selectedMissing = initial && value === initial.id && !results.some((p) => p.id === value)

  return (
    <div className="party-picker">
      <input
        type="search"
        placeholder="Search customers & suppliers…"
        aria-label="Search parties"
        value={search}
        onChange={(e) => setSearch(e.target.value)}
      />
      <select
        aria-label="Party"
        aria-invalid={invalid}
        value={value ?? ''}
        onChange={(e) => onChange(e.target.value || null)}
        onBlur={onBlur}
      >
        <option value="">{isFetching ? 'Searching…' : '— Choose a party —'}</option>
        {selectedMissing && <option value={initial.id}>{initial.display_name}</option>}
        {results.map((p) => (
          <option key={p.id} value={p.id}>
            {p.display_name}
          </option>
        ))}
      </select>
      {term && results.length === 0 && !isFetching && (
        <small className="muted">No matching parties.</small>
      )}
    </div>
  )
}

type SaveState = 'idle' | 'saving' | 'saved' | 'error'

/**
 * Review/edit form for an invoice.
 *
 * With `extraction`, fields are highlighted by AI confidence (amber = medium, red +
 * "Unverified" = low or missing) until the user edits them, and validation notes show
 * inline. With `onAutosave`, each field is saved when it loses focus (party: on change).
 * Party and a positive total are required; the server re-checks everything.
 *
 * Remount (change `key`) to load new values: the form deliberately doesn't reset when
 * `invoice` changes, so autosaves never clobber what the user is typing.
 */
export function InvoiceForm({
  invoice,
  submitLabel,
  onSubmit,
  onCancel,
  extraActions,
  extraction,
  onAutosave,
  requireReady = false,
  amountsLocked = false,
}: {
  invoice: Invoice
  submitLabel: string
  onSubmit: (input: InvoiceInput) => Promise<void>
  onCancel?: () => void
  extraActions?: ReactNode
  extraction?: Extraction | null
  onAutosave?: (patch: Partial<InvoiceInput>) => Promise<void>
  /** Disable submit until party and total are filled in. */
  requireReady?: boolean
  /** Invoice built from line items: amounts are computed, so show them read-only. */
  amountsLocked?: boolean
}) {
  const [formError, setFormError] = useState<string | null>(null)
  const [saveState, setSaveState] = useState<SaveState>('idle')
  const lastSaved = useRef<Partial<Record<FieldName, unknown>>>(toInput(toFormValues(invoice)))
  const {
    register,
    handleSubmit,
    control,
    setError,
    trigger,
    getValues,
    formState: { errors, isSubmitting, dirtyFields },
  } = useForm<FormValues>({
    defaultValues: toFormValues(invoice),
    mode: 'onBlur',
    reValidateMode: 'onChange',
  })
  const [partyId, total] = useWatch({ control, name: ['party_id', 'total'] })
  const ready = !requireReady || (!!partyId && !!total?.trim())

  function applyServerErrors(error: unknown): boolean {
    const fields = axios.isAxiosError<ApiErrorBody>(error)
      ? (error.response?.data?.error?.fields ?? {})
      : {}
    let applied = false
    for (const [key, messages] of Object.entries(fields)) {
      if ((FIELDS as string[]).includes(key)) {
        setError(key as FieldName, { type: 'server', message: messages.join(' ') }, { shouldFocus: !applied })
        applied = true
      }
    }
    return applied
  }

  async function autosave(name: FieldName) {
    if (!onAutosave) return
    if (!(await trigger(name))) return // invalid: the inline error explains why
    const value = toApiValue(name, getValues(name))
    if (lastSaved.current[name] === value) return
    setSaveState('saving')
    try {
      await onAutosave({ [name]: value } as Partial<InvoiceInput>)
      lastSaved.current[name] = value
      setSaveState('saved')
    } catch (error) {
      applyServerErrors(error)
      setSaveState('error')
    }
  }

  /** register() plus save-on-blur. */
  function field<K extends Exclude<FieldName, 'party_id'>>(
    name: K,
    rules?: RegisterOptions<FormValues, K>,
  ) {
    const registered = register(name, rules)
    return {
      ...registered,
      onBlur: async (event: { target: unknown; type?: unknown }) => {
        await registered.onBlur(event)
        void autosave(name)
      },
    }
  }

  const submit = handleSubmit(async (values) => {
    setFormError(null)
    try {
      await onSubmit(toInput(values))
    } catch (error) {
      if (!applyServerErrors(error)) setFormError(errorMessage(error))
    }
  })

  /** Confidence highlight for a field, unless the user has edited it. */
  function confidenceClass(name: FieldName): string {
    const source = EXTRACTED_FROM[name]
    if (!extraction || !source || dirtyFields[name]) return ''
    const extracted = extraction.fields[source]
    if (!extracted?.value || extracted.confidence === 'low') return ' conf-low'
    if (extracted.confidence === 'medium') return ' conf-medium'
    return ''
  }

  function unverified(name: FieldName) {
    return confidenceClass(name) === ' conf-low' ? (
      <span className="unverified" title="Not found or low confidence — please check">
        Unverified
      </span>
    ) : null
  }

  /** Validation notes from extraction that belong to this field. */
  function notesFor(name: FieldName) {
    const source = EXTRACTED_FROM[name]
    if (!extraction || !source || dirtyFields[name]) return null
    const notes = extraction.validation.notes.filter((n) => n.field === source)
    if (notes.length === 0) return null
    return (
      <>
        {notes.map((n) => (
          <small key={n.code} className="field-warning">
            <AlertTriangle size={12} aria-hidden="true" /> {n.message}
          </small>
        ))}
      </>
    )
  }

  const label = (name: FieldName, text: string, required = false) => (
    <span className="field-label">
      {text}
      {required && ' *'}
      {unverified(name)}
    </span>
  )

  const amount = (
    name: 'subtotal' | 'discount' | 'tax_amount' | 'total',
    text: string,
    required = false,
  ) => (
    <label className={`field${confidenceClass(name)}`}>
      {label(name, text, required)}
      <div className="input-prefix">
        <span aria-hidden="true">₹</span>
        <input
          type="text"
          inputMode="decimal"
          placeholder="0.00"
          aria-invalid={!!errors[name]}
          aria-required={required}
          readOnly={amountsLocked}
          {...field(name, {
            validate: (v) => {
              if (required && !v?.trim()) return 'Enter the invoice total.'
              const check = validateAmount(v ?? '')
              if (check !== true) return check
              if (required && Number(v.replace(/,/g, '')) <= 0)
                return 'The total must be greater than zero.'
              return true
            },
          })}
        />
      </div>
      <ErrorText error={errors[name]} />
      {notesFor(name)}
    </label>
  )

  const partyName = extraction?.fields.party_name?.value
  const matched = !!extraction?.validation.matched_party_id && partyId === extraction.validation.matched_party_id
  const newPartyParams = new URLSearchParams()
  if (partyName) newPartyParams.set('display_name', partyName)
  if (extraction?.fields.party_gstin?.value) newPartyParams.set('gstin', extraction.fields.party_gstin.value)
  if (extraction?.fields.party_address?.value)
    newPartyParams.set('billing_address', extraction.fields.party_address.value)
  const newPartyHref = `/parties/new${newPartyParams.size ? `?${newPartyParams}` : ''}`

  return (
    <form className="form-card invoice-form" onSubmit={submit} noValidate>
      {formError && (
        <p className="form-error" role="alert">
          {formError}
        </p>
      )}

      <div className="form-grid">
        <div className={`field${confidenceClass('party_id')}`}>
          <span className="field-label">
            Party *
            {matched && <span className="badge status-paid">Matched</span>}
            {unverified('party_id')}
          </span>
          <Controller
            control={control}
            name="party_id"
            rules={{ validate: (v) => !!v || 'Choose the customer or supplier for this invoice.' }}
            render={({ field: f }) => (
              <PartyPicker
                value={f.value}
                onChange={(id) => {
                  f.onChange(id)
                  void autosave('party_id') // a selection is a deliberate commit
                }}
                onBlur={f.onBlur}
                initial={invoice.party}
                invalid={!!errors.party_id}
              />
            )}
          />
          <ErrorText error={errors.party_id} />
          {partyName && (
            <small className="muted">
              On the document: <strong>{partyName}</strong>
              {!extraction?.validation.matched_party_id && ' (no matching party found)'}
            </small>
          )}
          <small>
            <Link to={newPartyHref} target="_blank" rel="noreferrer">
              + Create new party
            </Link>{' '}
            <span className="muted">(opens in a new tab, pre-filled from the document)</span>
          </small>
        </div>

        <label className="field">
          <span className="field-label">Direction *</span>
          <select {...field('direction', { required: 'Choose a direction.' })}>
            {(Object.keys(DIRECTION_LABELS) as InvoiceDirection[]).map((d) => (
              <option key={d} value={d}>
                {DIRECTION_LABELS[d]}
              </option>
            ))}
          </select>
          <ErrorText error={errors.direction} />
        </label>

        <label className={`field${confidenceClass('invoice_number')}`}>
          {label('invoice_number', 'Invoice number')}
          <input
            aria-invalid={!!errors.invoice_number}
            {...field('invoice_number', { validate: maxLength(100) })}
          />
          <ErrorText error={errors.invoice_number} />
          {notesFor('invoice_number')}
        </label>

        <label className={`field${confidenceClass('invoice_date')}`}>
          {label('invoice_date', 'Invoice date')}
          <input
            type="date"
            aria-invalid={!!errors.invoice_date}
            {...field('invoice_date', { validate: (v) => validateIsoDate(v ?? '') })}
          />
          <ErrorText error={errors.invoice_date} />
          {notesFor('invoice_date')}
        </label>

        <label className={`field${confidenceClass('due_date')}`}>
          {label('due_date', 'Due date')}
          <input
            type="date"
            aria-invalid={!!errors.due_date}
            {...field('due_date', {
              deps: ['invoice_date'],
              validate: (v, form) => {
                const check = validateIsoDate(v ?? '')
                if (check !== true) return check
                if (v && form.invoice_date && v < form.invoice_date)
                  return "Due date can't be before the invoice date."
                return true
              },
            })}
          />
          <ErrorText error={errors.due_date} />
          {notesFor('due_date')}
        </label>

        <label className={`field${confidenceClass('currency')}`}>
          {label('currency', 'Currency', true)}
          <input
            maxLength={3}
            className="uppercase"
            aria-invalid={!!errors.currency}
            {...field('currency', {
              validate: (v) =>
                /^[A-Za-z]{3}$/.test(v.trim()) || 'Use a 3-letter currency code, e.g. INR.',
            })}
          />
          <ErrorText error={errors.currency} />
          {notesFor('currency')}
        </label>
      </div>

      <div className="form-grid">
        {amount('subtotal', 'Subtotal')}
        {amount('discount', 'Discount')}
        {amount('tax_amount', 'Tax amount')}
        {amount('total', 'Total', true)}
      </div>
      <p className="muted small">
        {amountsLocked
          ? invoice.review_status === 'pending_review'
            ? 'Amounts come from the line items. Confirm the invoice first to edit its lines.'
            : 'Amounts come from the line items: edit them on the Line Items tab.'
          : "Amounts are stored as shown on the document; the total isn't recalculated."}
      </p>

      <label className="field">
        <span className="field-label">Description / notes</span>
        <textarea
          rows={3}
          aria-invalid={!!errors.description}
          {...field('description', { validate: maxLength(5000) })}
        />
        <ErrorText error={errors.description} />
      </label>

      <div className="form-actions">
        {onAutosave && (
          <span className="save-state small muted" aria-live="polite">
            {saveState === 'saving' && 'Saving…'}
            {saveState === 'saved' && 'All changes saved'}
            {saveState === 'error' && <span className="field-error">Couldn't save a change</span>}
          </span>
        )}
        {extraActions}
        {onCancel && (
          <button type="button" className="btn-secondary" onClick={onCancel}>
            Cancel
          </button>
        )}
        <button
          type="submit"
          className="btn-primary"
          disabled={isSubmitting || !ready}
          title={ready ? undefined : 'Choose a party and enter the total first'}
        >
          {isSubmitting && <span className="spinner" aria-hidden="true" />}
          {isSubmitting ? 'Saving…' : submitLabel}
        </button>
      </div>
    </form>
  )
}
