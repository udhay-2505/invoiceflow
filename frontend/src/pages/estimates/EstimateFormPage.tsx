import axios from 'axios'
import { useEffect, useRef, useState } from 'react'
import { Controller, useForm, useWatch } from 'react-hook-form'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { markEstimateSent, type EstimateInput } from '../../api/estimates'
import { errorMessage } from '../../api/client'
import { useMe } from '../../hooks/useAuth'
import { useEstimate, useNextEstimateNumber, useSaveEstimate } from '../../hooks/useEstimates'
import { useWorkspaceSettings } from '../../hooks/useSettings'
import type { ApiErrorBody, Estimate } from '../../types/api'
import { CURRENCIES } from '../../utils/lineItems'
import { maxLength, validateIsoDate } from '../../utils/validators'
import { todayInTimezone } from '../invoices/format'
import { PartyPicker } from '../invoices/InvoiceForm'
import { LineItemsEditor } from '../invoices/LineItemsEditor'
import { emptyRow, lineErrorsFromApi, rowsFromLines, validateRows, type LineRow } from '../invoices/lineRows'
import { EstimateStatusBadge } from './components'
import { PageSkeleton } from '../../components/ui/Skeleton'

interface HeaderValues {
  party_id: string | null
  estimate_number: string
  estimate_date: string
  valid_until: string
  currency: string
  notes: string
  terms: string
}

const HEADER_FIELDS: (keyof HeaderValues)[] = [
  'party_id',
  'estimate_number',
  'estimate_date',
  'valid_until',
  'currency',
  'notes',
  'terms',
]

function EstimateForm({ estimate }: { estimate: Estimate | null }) {
  const navigate = useNavigate()
  const workspace = useMe().data?.workspace
  const save = useSaveEstimate(estimate?.id)
  const defaultTax = useWorkspaceSettings().data?.default_tax_rate_bps
  const [rows, setRows] = useState<LineRow[]>(() =>
    estimate ? rowsFromLines(estimate.line_items) : [emptyRow(defaultTax)],
  )
  const [lineErrors, setLineErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [busy, setBusy] = useState<'draft' | 'send' | null>(null)

  const {
    register,
    handleSubmit,
    control,
    setValue,
    getValues,
    setError,
    formState: { errors },
  } = useForm<HeaderValues>({
    defaultValues: {
      party_id: estimate?.party?.id ?? null,
      estimate_number: estimate?.estimate_number ?? '',
      estimate_date: estimate?.estimate_date ?? todayInTimezone(workspace?.timezone),
      valid_until: estimate?.valid_until ?? '',
      currency: estimate?.currency ?? (workspace?.default_currency || 'INR'),
      notes: estimate?.notes ?? '',
      terms: estimate?.terms ?? '',
    },
    mode: 'onBlur',
    reValidateMode: 'onChange',
  })
  const [currency, estimateDate] = useWatch({ control, name: ['currency', 'estimate_date'] })

  // New estimates: pre-fill the next number unless the user typed their own.
  const { data: suggestedNumber } = useNextEstimateNumber(!estimate)
  const lastSuggestion = useRef('')
  useEffect(() => {
    if (!suggestedNumber) return
    const current = getValues('estimate_number').trim()
    if (current === '' || current === lastSuggestion.current) setValue('estimate_number', suggestedNumber)
    lastSuggestion.current = suggestedNumber
  }, [suggestedNumber, getValues, setValue])

  const submit = (andSend: boolean) =>
    handleSubmit(async (values) => {
      setFormError(null)
      const checked = validateRows(rows)
      setLineErrors(checked.errors ?? {})
      if (!checked.lines) return
      const number = values.estimate_number.trim()
      const input: EstimateInput = {
        party_id: values.party_id,
        // New + unchanged suggestion: the server assigns the number atomically.
        ...(estimate || (number && number !== suggestedNumber) ? { estimate_number: number } : {}),
        estimate_date: values.estimate_date,
        valid_until: values.valid_until || null,
        currency: values.currency,
        notes: values.notes.trim(),
        terms: values.terms.trim(),
        line_items: checked.lines,
      }
      setBusy(andSend ? 'send' : 'draft')
      try {
        const saved = await save.mutateAsync(input)
        if (andSend) await markEstimateSent(saved.id)
        navigate(`/estimates/${saved.id}`, { replace: true })
      } catch (error) {
        const fields = axios.isAxiosError<ApiErrorBody>(error) ? (error.response?.data?.error?.fields ?? {}) : {}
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
      } finally {
        setBusy(null)
      }
    })

  const sendLabel = estimate?.status === 'sent' ? 'Save and resend' : 'Save and send'

  return (
    <form className="form-card manual-invoice" onSubmit={(e) => e.preventDefault()} noValidate>
      {estimate?.status === 'expired' && (
        <p className="warning-banner" role="status">
          This estimate has expired. Saving your changes returns it to <strong>draft</strong>; send it again
          afterwards.
        </p>
      )}
      {formError && (
        <p className="form-error" role="alert">
          {formError}
        </p>
      )}

      <div className="form-grid">
        <div className="field">
          <span>Party</span>
          <Controller
            control={control}
            name="party_id"
            render={({ field }) => (
              <PartyPicker
                value={field.value}
                onChange={field.onChange}
                onBlur={field.onBlur}
                initial={estimate?.party ?? null}
                invalid={!!errors.party_id}
              />
            )}
          />
          <small className="muted">Needed before converting to an invoice.</small>
          {errors.party_id && <small className="field-error">{errors.party_id.message}</small>}
        </div>

        <label className="field">
          <span>Estimate number{estimate ? ' *' : ''}</span>
          <input
            aria-invalid={!!errors.estimate_number}
            placeholder={suggestedNumber ?? 'Auto-generated'}
            {...register('estimate_number', {
              validate: (v) => (estimate && !v.trim() ? 'Enter an estimate number.' : maxLength(50)(v)),
            })}
          />
          {!estimate && <small className="muted">Suggested next number; you can change it.</small>}
          {errors.estimate_number && <small className="field-error">{errors.estimate_number.message}</small>}
        </label>

        <label className="field">
          <span>Estimate date *</span>
          <input
            type="date"
            aria-invalid={!!errors.estimate_date}
            {...register('estimate_date', { required: 'Enter the estimate date.', validate: validateIsoDate })}
          />
          {errors.estimate_date && <small className="field-error">{errors.estimate_date.message}</small>}
        </label>

        <label className="field">
          <span>Valid until</span>
          <input
            type="date"
            min={estimateDate || undefined}
            aria-invalid={!!errors.valid_until}
            {...register('valid_until', {
              validate: (value, all) => {
                const check = validateIsoDate(value)
                if (check !== true) return check
                return !value || !all.estimate_date || value >= all.estimate_date
                  ? true
                  : "Valid until can't be before the estimate date."
              },
            })}
          />
          {errors.valid_until && <small className="field-error">{errors.valid_until.message}</small>}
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
      <LineItemsEditor rows={rows} onChange={setRows} errors={lineErrors} currency={currency} />

      <div className="form-row">
        <label className="field">
          <span>Notes</span>
          <textarea rows={3} {...register('notes', { validate: maxLength(5000) })} />
          {errors.notes && <small className="field-error">{errors.notes.message}</small>}
        </label>
        <label className="field">
          <span>Terms &amp; conditions</span>
          <textarea rows={3} placeholder="e.g. 50% advance, balance on delivery" {...register('terms', { validate: maxLength(5000) })} />
          {errors.terms && <small className="field-error">{errors.terms.message}</small>}
        </label>
      </div>

      <div className="form-actions">
        <button
          type="button"
          className="btn-secondary"
          onClick={() => navigate(estimate ? `/estimates/${estimate.id}` : '/estimates')}
          disabled={busy !== null}
        >
          Cancel
        </button>
        <button type="button" className="btn-secondary" onClick={submit(false)} disabled={busy !== null}>
          {busy === 'draft' ? 'Saving…' : estimate ? 'Save changes' : 'Save as draft'}
        </button>
        <button type="button" className="btn-primary" onClick={submit(true)} disabled={busy !== null}>
          {busy === 'send' ? 'Sending…' : sendLabel}
        </button>
      </div>
    </form>
  )
}

/** /estimates/new and /estimates/:id/edit */
export default function EstimateFormPage() {
  const { id } = useParams()
  const { data: estimate, isPending, isError, error } = useEstimate(id)
  // New estimates take their default tax rate from settings: wait for them.
  const settingsPending = useWorkspaceSettings().isPending

  if ((id && isPending) || settingsPending) return <PageSkeleton variant="form" />
  if (id && isError) return <p className="form-error">{errorMessage(error)}</p>

  const locked = estimate && (estimate.status === 'converted' || estimate.status === 'accepted' || estimate.status === 'rejected')

  return (
    <>
      <div className="page-header">
        <div>
          <Link to={estimate ? `/estimates/${estimate.id}` : '/estimates'} className="muted small">
            ← {estimate ? `Estimate ${estimate.estimate_number}` : 'All estimates'}
          </Link>
          <h1>
            {estimate ? `Edit estimate ${estimate.estimate_number}` : 'New estimate'}{' '}
            {estimate && <EstimateStatusBadge status={estimate.status} />}
          </h1>
        </div>
      </div>
      {locked ? (
        <p className="warning-banner">
          A {estimate.status} estimate can't be edited.{' '}
          <Link to={`/estimates/${estimate.id}`}>Back to the estimate</Link>
        </p>
      ) : (
        <EstimateForm key={estimate?.id ?? 'new'} estimate={estimate ?? null} />
      )}
    </>
  )
}
