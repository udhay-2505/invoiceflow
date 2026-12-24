import axios from 'axios'
import { useEffect, useRef, useState } from 'react'
import { Controller, useForm, useWatch } from 'react-hook-form'
import { useNavigate, useSearchParams } from 'react-router-dom'
import type { ManualInvoiceInput } from '../../api/invoices'
import { errorMessage } from '../../api/client'
import { useMe } from '../../hooks/useAuth'
import { useParty } from '../../hooks/useParties'
import { useWorkspaceSettings } from '../../hooks/useSettings'
import { useCreateManualInvoice, useNextInvoiceNumber } from '../../hooks/useInvoices'
import type { ApiErrorBody, InvoiceDirection } from '../../types/api'
import { CURRENCIES } from '../../utils/lineItems'
import { validateIsoDate } from '../../utils/validators'
import { todayInTimezone } from './format'
import { PartyPicker } from './InvoiceForm'
import { LineItemsEditor } from './LineItemsEditor'
import { emptyRow, lineErrorsFromApi, validateRows, type LineRow } from './lineRows'
import { useAutoTaxType } from '../../hooks/useTaxTypeSuggestion'
import { ShippingFields } from './shipping/ShippingFields'
import {
  emptyShipping,
  shippingErrors,
  shippingErrorsFromApi,
  shippingPayload,
  shippingWithWorkspaceBank,
  type ShippingFormValues,
} from './shipping/shippingForm'


interface HeaderValues {
  direction: InvoiceDirection
  party_id: string | null
  invoice_number: string
  invoice_date: string
  due_date: string
  currency: string
  notes: string
}

/** "2026-12-10" + 30 -> "2027-01-09"; '' when there are no default payment terms. */
function addDays(isoDate: string, days: number | null | undefined): string {
  if (days === null || days === undefined) return ''
  const [y, m, d] = isoDate.split('-').map(Number)
  return new Date(Date.UTC(y, m - 1, d + days)).toISOString().slice(0, 10)
}

const HEADER_FIELDS: (keyof HeaderValues)[] = [
  'direction',
  'party_id',
  'invoice_number',
  'invoice_date',
  'due_date',
  'currency',
  'notes',
]

/**
 * Create a confirmed invoice from line items (no document). The invoice number is
 * pre-filled with the next auto-generated one; left as is, the server assigns the number
 * when saving (so two people creating at once never get the same one).
 */
export function ManualInvoiceForm() {
  const navigate = useNavigate()
  const workspace = useMe().data?.workspace
  const create = useCreateManualInvoice()
  const settings = useWorkspaceSettings().data
  // /invoices/new?party_id=… (e.g. "Re-engage" on Reports → Clients) pre-selects the party.
  const prefillPartyId = useSearchParams()[0].get('party_id')
  const prefillParty = useParty(prefillPartyId ?? undefined).data
  const [rows, setRows] = useState<LineRow[]>(() => [emptyRow(settings?.default_tax_rate_bps)])
  const [lineErrors, setLineErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [invoiceType, setInvoiceType] = useState<'standard' | 'shipping'>('standard')
  const [shipping, setShipping] = useState<ShippingFormValues>(emptyShipping)
  const [shipErrors, setShipErrors] = useState<Record<string, string>>({})

  const {
    register,
    handleSubmit,
    control,
    setValue,
    setError,
    getValues,
    formState: { errors, isSubmitting },
  } = useForm<HeaderValues>({
    defaultValues: {
      direction: 'incoming',
      party_id: prefillPartyId,
      invoice_number: '',
      invoice_date: todayInTimezone(workspace?.timezone),
      due_date: addDays(todayInTimezone(workspace?.timezone), workspace?.default_payment_terms_days),
      currency: workspace?.default_currency || 'INR',
      notes: '',
    },
    mode: 'onBlur',
    reValidateMode: 'onChange',
  })
  const [direction, currency, invoiceDate, partyId] = useWatch({
    control,
    name: ['direction', 'currency', 'invoice_date', 'party_id'],
  })
  // Picking a party sets every line's tax type from the GSTINs (still overridable).
  const taxSuggestion = useAutoTaxType(partyId, rows, setRows)

  // Pre-fill the next number for this direction. Replace it when the direction changes,
  // unless the user has typed their own (the field no longer holds our last suggestion).
  const { data: suggestedNumber } = useNextInvoiceNumber(direction)
  const lastSuggestion = useRef('')
  useEffect(() => {
    if (!suggestedNumber) return
    const current = getValues('invoice_number').trim()
    if (current === '' || current === lastSuggestion.current) {
      setValue('invoice_number', suggestedNumber)
    }
    lastSuggestion.current = suggestedNumber
  }, [suggestedNumber, getValues, setValue])

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    const checked = validateRows(rows)
    setLineErrors(checked.errors ?? {})
    const isShipping = invoiceType === 'shipping'
    const shipCheck = isShipping ? shippingErrors(shipping) : {}
    setShipErrors(shipCheck)
    if (!checked.lines || Object.keys(shipCheck).length) return

    const number = values.invoice_number.trim()
    const input: ManualInvoiceInput = {
      direction: values.direction,
      party_id: values.party_id!,
      // Unchanged suggestion: let the server assign it atomically.
      ...(number && number !== suggestedNumber ? { invoice_number: number } : {}),
      invoice_date: values.invoice_date,
      due_date: values.due_date || null,
      currency: values.currency,
      notes: values.notes.trim(),
      line_items: checked.lines,
      ...(isShipping ? { shipping_details: shippingPayload(shipping) } : {}),
    }
    try {
      const invoice = await create.mutateAsync(input)
      navigate(`/invoices/${invoice.id}`, { replace: true })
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
      const fromShipping = shippingErrorsFromApi(fields, 'shipping_details.')
      if (Object.keys(fromShipping).length) {
        setShipErrors(fromShipping)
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

      <div className="field invoice-type-field">
        <span>Invoice type</span>
        <div className="segmented" role="group" aria-label="Invoice type">
          {(
            [
              ['standard', 'Standard'],
              ['shipping', 'Shipping'],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              aria-pressed={invoiceType === value}
              onClick={() => {
                setInvoiceType(value)
                if (value === 'shipping' && settings) setShipping((current) => shippingWithWorkspaceBank(current, settings))
              }}
            >
              {label}
            </button>
          ))}
        </div>
        <small className="muted">
          {invoiceType === 'shipping'
            ? 'Adds consignee, shipment, container and bank details, and prints the shipping layout with the total rounded to the rupee.'
            : 'A regular tax invoice.'}
        </small>
      </div>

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
                initial={
                  prefillParty ? { id: prefillParty.id, display_name: prefillParty.display_name, email: prefillParty.email ?? '' } : null
                }
                invalid={!!errors.party_id}
              />
            )}
          />
          {errors.party_id && <small className="field-error">{errors.party_id.message}</small>}
        </div>

        <label className="field">
          <span>Invoice number</span>
          <input
            aria-invalid={!!errors.invoice_number}
            placeholder={suggestedNumber ?? 'Auto-generated'}
            {...register('invoice_number', {
              maxLength: { value: 100, message: 'Keep it under 100 characters.' },
            })}
          />
          <small className="muted">Suggested next number; you can change it.</small>
          {errors.invoice_number && (
            <small className="field-error">{errors.invoice_number.message}</small>
          )}
        </label>

        <label className="field">
          <span>Invoice date *</span>
          <input
            type="date"
            aria-invalid={!!errors.invoice_date}
            {...register('invoice_date', {
              required: 'Enter the invoice date.',
              validate: validateIsoDate,
            })}
          />
          {errors.invoice_date && (
            <small className="field-error">{errors.invoice_date.message}</small>
          )}
        </label>

        <label className="field">
          <span>Due date</span>
          <input
            type="date"
            min={invoiceDate || undefined}
            aria-invalid={!!errors.due_date}
            {...register('due_date', {
              validate: (value, all) => {
                const check = validateIsoDate(value)
                if (check !== true) return check
                return !value || !all.invoice_date || value >= all.invoice_date
                  ? true
                  : "Due date can't be before the invoice date."
              },
            })}
          />
          {errors.due_date && <small className="field-error">{errors.due_date.message}</small>}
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

      {invoiceType === 'shipping' && (
        <>
          <h2 className="section-title">Shipping details</h2>
          <ShippingFields values={shipping} onChange={setShipping} errors={shipErrors} />
        </>
      )}

      <label className="field">
        <span>Notes</span>
        <textarea
          rows={3}
          aria-invalid={!!errors.notes}
          {...register('notes', { maxLength: { value: 5000, message: 'Keep notes under 5000 characters.' } })}
        />
        {errors.notes && <small className="field-error">{errors.notes.message}</small>}
      </label>

      <div className="form-actions">
        <button type="button" className="btn-secondary" onClick={() => navigate('/invoices')}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {isSubmitting ? 'Saving…' : 'Save invoice'}
        </button>
      </div>
    </form>
  )
}
