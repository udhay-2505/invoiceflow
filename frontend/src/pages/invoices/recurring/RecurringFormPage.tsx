import axios from 'axios'
import { useState } from 'react'
import { Controller, useForm, useWatch } from 'react-hook-form'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { errorMessage } from '../../../api/client'
import type { RecurringInvoiceInput } from '../../../api/recurring'
import { Topbar } from '../../../components/layout/Topbar'
import { Badge } from '../../../components/ui'
import { PageSkeleton } from '../../../components/ui/Skeleton'
import { useMe } from '../../../hooks/useAuth'
import { useRecurringInvoice, useSaveRecurringInvoice } from '../../../hooks/useRecurring'
import { useWorkspaceSettings } from '../../../hooks/useSettings'
import type { ApiErrorBody, InvoiceDirection, RecurringFrequency, RecurringInvoice } from '../../../types/api'
import '../../../styles/pages/invoices.css'
import { formatDate } from '../../../utils/dates'
import { CURRENCIES } from '../../../utils/lineItems'
import { validateIsoDate } from '../../../utils/validators'
import { todayInTimezone } from '../format'
import { PartyPicker } from '../InvoiceForm'
import { InvoiceSectionTabs } from '../InvoiceSectionTabs'
import { LineItemsEditor } from '../LineItemsEditor'
import { emptyRow, lineErrorsFromApi, rowsFromLines, validateRows, type LineRow } from '../lineRows'
import { FREQUENCIES, FREQUENCY_LABELS, RECURRING_STATUS_LABELS, RECURRING_STATUS_TONES } from './labels'
import { useAutoTaxType } from '../../../hooks/useTaxTypeSuggestion'

interface HeaderValues {
  direction: InvoiceDirection
  party_id: string | null
  frequency: RecurringFrequency
  start_date: string
  end_date: string
  currency: string
  description: string
}

const HEADER_FIELDS: (keyof HeaderValues)[] = [
  'direction',
  'party_id',
  'frequency',
  'start_date',
  'end_date',
  'currency',
  'description',
]

const EVERY: Record<RecurringFrequency, string> = {
  weekly: 'every week',
  monthly: 'every month',
  quarterly: 'every 3 months',
  yearly: 'every year',
}

/** /invoices/recurring/new and /invoices/recurring/:id/edit */
export default function RecurringFormPage() {
  const { id } = useParams()
  const existing = useRecurringInvoice(id)
  const settingsReady = !useWorkspaceSettings().isPending
  const editing = !!id

  let body
  if (!settingsReady || (editing && existing.isPending)) body = <PageSkeleton variant="form" />
  else if (editing && existing.isError) body = <p className="form-error">{errorMessage(existing.error)}</p>
  else body = <RecurringForm key={existing.data?.id ?? 'new'} recurring={existing.data} />

  const status = existing.data?.status
  return (
    <>
      <Topbar
        title={editing ? 'Edit recurring invoice' : 'New recurring invoice'}
        subtitle={
          existing.data ? (
            <>
              <Badge tone={RECURRING_STATUS_TONES[existing.data.status]}>
                {RECURRING_STATUS_LABELS[existing.data.status]}
              </Badge>{' '}
              {status === 'active' && <>Next invoice {formatDate(existing.data.next_date)}</>}
              {status === 'paused' && 'Resume it from the recurring list to generate invoices again.'}
              {status === 'ended' && 'Past its end date: set a later end date to restart it.'}
            </>
          ) : undefined
        }
        actions={
          <Link to="/invoices/recurring" className="btn-secondary">
            Back to recurring
          </Link>
        }
      />
      <InvoiceSectionTabs />
      {body}
    </>
  )
}

function RecurringForm({ recurring }: { recurring?: RecurringInvoice }) {
  const navigate = useNavigate()
  const workspace = useMe().data?.workspace
  const settings = useWorkspaceSettings().data
  const save = useSaveRecurringInvoice(recurring?.id)
  const [rows, setRows] = useState<LineRow[]>(() =>
    recurring ? rowsFromLines(recurring.line_items) : [emptyRow(settings?.default_tax_rate_bps)],
  )
  const [lineErrors, setLineErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState<string | null>(null)

  const {
    register,
    handleSubmit,
    control,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<HeaderValues>({
    defaultValues: {
      direction: recurring?.direction ?? 'incoming',
      party_id: recurring?.party.id ?? null,
      frequency: recurring?.frequency ?? 'monthly',
      start_date: recurring?.start_date ?? todayInTimezone(workspace?.timezone),
      end_date: recurring?.end_date ?? '',
      currency: recurring?.currency ?? (workspace?.default_currency || 'INR'),
      description: recurring?.description ?? '',
    },
    mode: 'onBlur',
    reValidateMode: 'onChange',
  })
  const [currency, frequency, startDate, partyId] = useWatch({
    control,
    name: ['currency', 'frequency', 'start_date', 'party_id'],
  })
  // Changing the party re-sets every line's tax type from the GSTINs; opening an existing
  // schedule keeps its saved choices.
  const taxSuggestion = useAutoTaxType(partyId, rows, setRows, recurring?.party.id ?? null)

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    const checked = validateRows(rows)
    setLineErrors(checked.errors ?? {})
    if (!checked.lines) return

    const input: RecurringInvoiceInput = {
      party_id: values.party_id!,
      direction: values.direction,
      frequency: values.frequency,
      start_date: values.start_date,
      end_date: values.end_date || null,
      currency: values.currency,
      description: values.description.trim(),
      line_items: checked.lines,
    }
    try {
      await save.mutateAsync(input)
      navigate('/invoices/recurring', { replace: true })
    } catch (error) {
      const fields = axios.isAxiosError<ApiErrorBody>(error)
        ? (error.response?.data?.error?.fields ?? {})
        : {}
      let applied = false
      for (const name of HEADER_FIELDS) {
        if (fields[name]) {
          setError(name, { type: 'server', message: fields[name].join(' ') })
          applied = true
        }
      }
      const fromLines = lineErrorsFromApi(fields)
      if (Object.keys(fromLines).length) {
        setLineErrors(fromLines)
        applied = true
      }
      if (!applied) setFormError(errorMessage(error))
    }
  })

  return (
    <form className="form-card manual-invoice" onSubmit={onSubmit} noValidate>
      {formError && (
        <p className="form-error" role="alert">
          {formError}
        </p>
      )}

      <div className="form-grid">
        <div className="field">
          <span>Direction</span>
          <Controller
            control={control}
            name="direction"
            render={({ field }) => (
              <div className="segmented" role="group" aria-label="Direction">
                {(
                  [
                    ['incoming', 'Receivable (incoming)'],
                    ['outgoing', 'Payable (outgoing)'],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={field.value === value}
                    onClick={() => field.onChange(value)}
                  >
                    {label}
                  </button>
                ))}
              </div>
            )}
          />
        </div>

        <div className="field">
          <span>Party *</span>
          <Controller
            control={control}
            name="party_id"
            rules={{ required: 'Choose the customer or supplier.' }}
            render={({ field }) => (
              <PartyPicker
                value={field.value}
                onChange={field.onChange}
                onBlur={field.onBlur}
                initial={recurring ? recurring.party : null}
                invalid={!!errors.party_id}
              />
            )}
          />
          {errors.party_id && <small className="field-error">{errors.party_id.message}</small>}
        </div>

        <label className="field">
          <span>Repeats *</span>
          <select aria-invalid={!!errors.frequency} {...register('frequency', { required: true })}>
            {FREQUENCIES.map((value) => (
              <option key={value} value={value}>
                {FREQUENCY_LABELS[value]}
              </option>
            ))}
          </select>
          {errors.frequency && <small className="field-error">{errors.frequency.message}</small>}
        </label>

        <label className="field">
          <span>Start date *</span>
          <input
            type="date"
            aria-invalid={!!errors.start_date}
            {...register('start_date', { required: 'Enter the start date.', validate: validateIsoDate })}
          />
          <small className="muted">
            The first invoice is dated this day, then {EVERY[frequency]} after it.
            {recurring && ' Changing it reschedules from today.'}
          </small>
          {errors.start_date && <small className="field-error">{errors.start_date.message}</small>}
        </label>

        <label className="field">
          <span>End date</span>
          <input
            type="date"
            min={startDate || undefined}
            aria-invalid={!!errors.end_date}
            {...register('end_date', {
              validate: (value, all) => {
                const check = validateIsoDate(value)
                if (check !== true) return check
                return !value || !all.start_date || value >= all.start_date
                  ? true
                  : "The end date can't be before the start date."
              },
            })}
          />
          <small className="muted">Leave empty to keep generating until you pause or delete it.</small>
          {errors.end_date && <small className="field-error">{errors.end_date.message}</small>}
        </label>

        <label className="field">
          <span>Currency</span>
          <select {...register('currency')}>
            {CURRENCIES.map((code) => (
              <option key={code} value={code}>
                {code}
              </option>
            ))}
          </select>
        </label>
      </div>

      <h2 className="section-title">Line items</h2>
      <LineItemsEditor rows={rows} onChange={setRows} errors={lineErrors} currency={currency} gst suggestion={taxSuggestion} />

      <label className="field">
        <span>Description</span>
        <textarea
          rows={3}
          placeholder="Copied onto every generated invoice"
          aria-invalid={!!errors.description}
          {...register('description', {
            maxLength: { value: 5000, message: 'Keep the description under 5000 characters.' },
          })}
        />
        {errors.description && <small className="field-error">{errors.description.message}</small>}
      </label>

      <p className="muted small">
        Each invoice is created as <strong>pending review</strong> and listed under Needs review on the
        Recurring page, so you can check it before it's confirmed.
      </p>

      <div className="form-actions">
        <button type="button" className="btn-secondary" onClick={() => navigate('/invoices/recurring')}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {isSubmitting ? 'Saving…' : recurring ? 'Save changes' : 'Create recurring invoice'}
        </button>
      </div>
    </form>
  )
}
