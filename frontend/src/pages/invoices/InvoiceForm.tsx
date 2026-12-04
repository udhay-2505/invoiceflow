import axios from 'axios'
import { useEffect, useState, type ReactNode } from 'react'
import { Controller, useForm, type FieldError } from 'react-hook-form'
import { Link } from 'react-router-dom'
import type { InvoiceInput } from '../../api/invoices'
import { errorMessage } from '../../api/client'
import { useParties } from '../../hooks/useParties'
import type { ApiErrorBody, Invoice, InvoiceDirection } from '../../types/api'
import { maxLength, validateAmount, validateIsoDate } from '../../utils/validators'
import { DIRECTION_LABELS } from './format'

type FormValues = InvoiceInput

const FIELDS: (keyof FormValues)[] = [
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

function toInput(values: FormValues): InvoiceInput {
  return {
    ...values,
    invoice_number: values.invoice_number.trim(),
    invoice_date: values.invoice_date || null,
    due_date: values.due_date || null,
    currency: values.currency.trim().toUpperCase(),
  }
}

function ErrorText({ error }: { error?: FieldError }) {
  return error ? (
    <small className="field-error" role="alert">
      {error.message}
    </small>
  ) : null
}

/** Searchable party select: type to search, then pick from the matches. */
function PartyPicker({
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
  const { data, isFetching } = useParties({ search: term || undefined, page_size: 20 })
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

/**
 * Review/edit form for an invoice. Party and a positive total are required in the UI
 * because confirming (and editing a confirmed invoice) needs them; the server
 * re-checks everything.
 */
export function InvoiceForm({
  invoice,
  submitLabel,
  onSubmit,
  onCancel,
  extraActions,
}: {
  invoice: Invoice
  submitLabel: string
  onSubmit: (input: InvoiceInput) => Promise<void>
  onCancel?: () => void
  extraActions?: ReactNode
}) {
  const [formError, setFormError] = useState<string | null>(null)
  const {
    register,
    handleSubmit,
    control,
    setError,
    reset,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    defaultValues: toFormValues(invoice),
    mode: 'onBlur',
    reValidateMode: 'onChange',
  })

  useEffect(() => reset(toFormValues(invoice)), [invoice, reset])

  const submit = handleSubmit(async (values) => {
    setFormError(null)
    try {
      await onSubmit(toInput(values))
    } catch (error) {
      const fields = axios.isAxiosError<ApiErrorBody>(error)
        ? (error.response?.data?.error?.fields ?? {})
        : {}
      let applied = false
      for (const [key, messages] of Object.entries(fields)) {
        if ((FIELDS as string[]).includes(key)) {
          setError(key as keyof FormValues, { type: 'server', message: messages.join(' ') }, { shouldFocus: !applied })
          applied = true
        }
      }
      if (!applied) setFormError(errorMessage(error))
    }
  })

  const amount = (name: 'subtotal' | 'discount' | 'tax_amount' | 'total', label: string, required = false) => (
    <label className="field">
      <span>
        {label}
        {required && ' *'}
      </span>
      <input
        type="text"
        inputMode="decimal"
        placeholder="0.00"
        aria-invalid={!!errors[name]}
        aria-required={required}
        {...register(name, {
          validate: (v) => {
            if (required && !v?.trim()) return 'Enter the invoice total.'
            const check = validateAmount(v ?? '')
            if (check !== true) return check
            if (required && Number(v.replace(/,/g, '')) <= 0) return 'The total must be greater than zero.'
            return true
          },
        })}
      />
      <ErrorText error={errors[name]} />
    </label>
  )

  return (
    <form className="form-card invoice-form" onSubmit={submit} noValidate>
      {formError && (
        <p className="form-error" role="alert">
          {formError}
        </p>
      )}

      <div className="form-grid">
        <div className="field">
          <span>Party *</span>
          <Controller
            control={control}
            name="party_id"
            rules={{ validate: (v) => !!v || 'Choose the customer or supplier for this invoice.' }}
            render={({ field }) => (
              <PartyPicker
                value={field.value}
                onChange={field.onChange}
                onBlur={field.onBlur}
                initial={invoice.party}
                invalid={!!errors.party_id}
              />
            )}
          />
          <ErrorText error={errors.party_id} />
          <small>
            <Link to="/parties/new" target="_blank" rel="noreferrer">
              Add a new party
            </Link>{' '}
            <span className="muted">(opens in a new tab)</span>
          </small>
        </div>

        <label className="field">
          <span>Direction *</span>
          <select {...register('direction', { required: 'Choose a direction.' })}>
            {(Object.keys(DIRECTION_LABELS) as InvoiceDirection[]).map((d) => (
              <option key={d} value={d}>
                {DIRECTION_LABELS[d]}
              </option>
            ))}
          </select>
          <ErrorText error={errors.direction} />
        </label>

        <label className="field">
          <span>Invoice number</span>
          <input aria-invalid={!!errors.invoice_number} {...register('invoice_number', { validate: maxLength(100) })} />
          <ErrorText error={errors.invoice_number} />
        </label>

        <label className="field">
          <span>Invoice date</span>
          <input type="date" aria-invalid={!!errors.invoice_date} {...register('invoice_date', { validate: (v) => validateIsoDate(v ?? '') })} />
          <ErrorText error={errors.invoice_date} />
        </label>

        <label className="field">
          <span>Due date</span>
          <input
            type="date"
            aria-invalid={!!errors.due_date}
            {...register('due_date', {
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
        </label>

        <label className="field">
          <span>Currency *</span>
          <input
            maxLength={3}
            className="uppercase"
            aria-invalid={!!errors.currency}
            {...register('currency', {
              validate: (v) => /^[A-Za-z]{3}$/.test(v.trim()) || 'Use a 3-letter currency code, e.g. INR.',
            })}
          />
          <ErrorText error={errors.currency} />
        </label>
      </div>

      <div className="form-grid">
        {amount('subtotal', 'Subtotal')}
        {amount('discount', 'Discount')}
        {amount('tax_amount', 'Tax amount')}
        {amount('total', 'Total', true)}
      </div>
      <p className="muted small">Amounts are stored as shown on the document; the total isn't recalculated.</p>

      <label className="field">
        <span>Description / notes</span>
        <textarea rows={3} aria-invalid={!!errors.description} {...register('description', { validate: maxLength(5000) })} />
        <ErrorText error={errors.description} />
      </label>

      <div className="form-actions">
        {extraActions}
        {onCancel && (
          <button type="button" className="btn-secondary" onClick={onCancel}>
            Cancel
          </button>
        )}
        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {isSubmitting ? 'Saving…' : submitLabel}
        </button>
      </div>
    </form>
  )
}
