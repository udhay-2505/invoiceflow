import axios from 'axios'
import { useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import { overpaymentFrom, type PaymentInput } from '../../api/payments'
import { errorMessage } from '../../api/client'
import { useMe } from '../../hooks/useAuth'
import { useSavePayment } from '../../hooks/usePayments'
import type { ApiErrorBody, Payment, PaymentMethod, PaymentResult } from '../../types/api'
import { newUuid } from '../../utils/uuid'
import { maxLength, validateAmount, validateIsoDate } from '../../utils/validators'
import { formatAmount, PAYMENT_METHOD_LABELS, todayInTimezone } from './format'

interface FormValues {
  amount: string
  payment_date: string
  method: PaymentMethod
  reference: string
  notes: string
}

const FIELDS: (keyof FormValues)[] = ['amount', 'payment_date', 'method', 'reference', 'notes']
const MAX_RECEIPT_BYTES = 10 * 1024 * 1024

/** Paise as an integer from a decimal string ("1,234.5" -> 123450), or null. */
function toPaise(amount: string): number | null {
  const m = /^(\d+)(?:\.(\d{1,2}))?$/.exec(amount.replace(/,/g, '').trim())
  return m ? Number(m[1]) * 100 + Number((m[2] ?? '').padEnd(2, '0')) : null
}

/**
 * Add or edit a payment. A new payment gets one idempotency key when the form opens:
 * a retry (e.g. after a network error) resends the same key so it can't be recorded
 * twice. Confirming an overpayment re-submits with a NEW key.
 */
export function PaymentForm({
  invoiceId,
  payment,
  existing,
  defaultAmount,
  onSaved,
  onCancel,
}: {
  invoiceId: string
  payment?: Payment
  existing: Payment[]
  defaultAmount?: string
  onSaved: (result: PaymentResult) => void
  onCancel: () => void
}) {
  const save = useSavePayment(invoiceId, payment?.id)
  // "Today" is the workspace's date (its IANA timezone), not the browser's.
  const workspaceTimezone = useMe().data?.workspace.timezone
  const [idempotencyKey, setIdempotencyKey] = useState(newUuid)
  const [overpaidBy, setOverpaidBy] = useState<string | null>(null)
  const [formError, setFormError] = useState<string | null>(null)
  const [receipt, setReceipt] = useState<File | null>(null)
  const [receiptError, setReceiptError] = useState<string | null>(null)

  const {
    register,
    handleSubmit,
    control,
    setError,
    formState: { errors },
  } = useForm<FormValues>({
    mode: 'onBlur',
    reValidateMode: 'onChange',
    defaultValues: {
      amount: payment?.amount ?? defaultAmount ?? '',
      payment_date: payment?.payment_date ?? todayInTimezone(workspaceTimezone),
      method: payment?.method ?? 'upi',
      reference: payment?.reference ?? '',
      notes: payment?.notes ?? '',
    },
  })

  // Non-blocking hint: another payment on this invoice with the same amount and date.
  const [amount, date] = useWatch({ control, name: ['amount', 'payment_date'] })
  const amountPaise = toPaise(amount ?? '')
  const looksDuplicate =
    amountPaise !== null &&
    existing.some(
      (p) => p.id !== payment?.id && p.payment_date === date && toPaise(p.amount) === amountPaise,
    )

  async function submit(values: FormValues, confirmOverpayment: boolean, key: string) {
    setFormError(null)
    const input: PaymentInput = {
      amount: values.amount.replace(/,/g, '').trim(),
      payment_date: values.payment_date,
      method: values.method,
      reference: values.reference.trim(),
      notes: values.notes.trim(),
      is_overpayment_confirmed: confirmOverpayment,
      ...(payment ? {} : { idempotency_key: key }),
    }
    try {
      const result = await save.mutateAsync({ input, receipt })
      onSaved(result)
    } catch (error) {
      const excess = overpaymentFrom(error)
      if (excess !== null) {
        setOverpaidBy(excess)
        return
      }
      const fields = axios.isAxiosError<ApiErrorBody>(error)
        ? (error.response?.data?.error?.fields ?? {})
        : {}
      let applied = false
      for (const [name, messages] of Object.entries(fields)) {
        if ((FIELDS as string[]).includes(name)) {
          setError(name as keyof FormValues, { type: 'server', message: messages.join(' ') })
          applied = true
        }
      }
      if (fields.file) setReceiptError(fields.file.join(' '))
      else if (!applied) setFormError(errorMessage(error))
      // Same idempotency key stays in place, so retrying can't double-record.
    }
  }

  const onSubmit = handleSubmit((values) => submit(values, false, idempotencyKey))

  const onConfirmOverpayment = handleSubmit((values) => {
    const freshKey = newUuid() // a confirmed re-submission is a new submission
    setIdempotencyKey(freshKey)
    setOverpaidBy(null)
    return submit(values, true, freshKey)
  })

  const busy = save.isPending

  if (overpaidBy !== null) {
    return (
      <div className="overpay-confirm" role="alertdialog" aria-labelledby="overpay-title">
        <p id="overpay-title" className="warning-banner">
          This payment exceeds the invoice total by <strong>{formatAmount(overpaidBy)}</strong>.
          Confirm to proceed.
        </p>
        <div className="form-actions">
          <button type="button" className="btn-secondary" onClick={() => setOverpaidBy(null)} disabled={busy}>
            Cancel
          </button>
          <button type="button" className="btn-primary" onClick={onConfirmOverpayment} disabled={busy}>
            {busy && <span className="spinner" aria-hidden="true" />}
            Confirm overpayment
          </button>
        </div>
      </div>
    )
  }

  return (
    <form className="payment-form" onSubmit={onSubmit} noValidate>
      {formError && (
        <p className="form-error" role="alert">
          {formError}
        </p>
      )}
      {looksDuplicate && (
        <p className="warning-banner" role="status">
          A payment with this amount and date already exists for this invoice.
        </p>
      )}

      <div className="form-grid">
        <label className="field">
          <span>Amount *</span>
          <div className="input-prefix">
            <span aria-hidden="true">₹</span>
            <input
              type="text"
              inputMode="decimal"
              placeholder="0.00"
              autoFocus
              aria-invalid={!!errors.amount}
              {...register('amount', {
                validate: (v) => {
                  if (!v?.trim()) return 'Enter the amount paid.'
                  const check = validateAmount(v)
                  if (check !== true) return check
                  return (toPaise(v) ?? 0) > 0 || 'The amount must be greater than zero.'
                },
              })}
            />
          </div>
          {errors.amount && <small className="field-error">{errors.amount.message}</small>}
        </label>

        <label className="field">
          <span>Payment date *</span>
          <input
            type="date"
            aria-invalid={!!errors.payment_date}
            {...register('payment_date', {
              validate: (v) => (!v ? 'Choose the payment date.' : validateIsoDate(v)),
            })}
          />
          {errors.payment_date && <small className="field-error">{errors.payment_date.message}</small>}
        </label>

        <label className="field">
          <span>Method *</span>
          <select {...register('method', { required: 'Choose a method.' })}>
            {/* "Online" payments are recorded by the Razorpay webhook, not entered by hand. */}
            {(Object.keys(PAYMENT_METHOD_LABELS) as PaymentMethod[])
              .filter((m) => m !== 'online' || payment?.method === 'online')
              .map((m) => (
              <option key={m} value={m}>
                {PAYMENT_METHOD_LABELS[m]}
              </option>
            ))}
          </select>
          {errors.method && <small className="field-error">{errors.method.message}</small>}
        </label>

        <label className="field">
          <span>Reference</span>
          <input
            placeholder="UTR / cheque no."
            aria-invalid={!!errors.reference}
            {...register('reference', { validate: maxLength(255) })}
          />
          {errors.reference && <small className="field-error">{errors.reference.message}</small>}
        </label>
      </div>

      <label className="field">
        <span>Notes</span>
        <textarea rows={2} aria-invalid={!!errors.notes} {...register('notes', { validate: maxLength(5000) })} />
        {errors.notes && <small className="field-error">{errors.notes.message}</small>}
      </label>

      <label className="field">
        <span>Receipt (optional)</span>
        <input
          type="file"
          accept="application/pdf,image/jpeg,image/png,.pdf,.jpg,.jpeg,.png"
          onChange={(e) => {
            const file = e.target.files?.[0] ?? null
            setReceiptError(null)
            if (file && file.size > MAX_RECEIPT_BYTES) {
              setReceiptError('The file is larger than 10 MB.')
              setReceipt(null)
              e.target.value = ''
              return
            }
            setReceipt(file)
          }}
        />
        {receiptError && <small className="field-error">{receiptError}</small>}
      </label>

      <div className="form-actions">
        <button type="button" className="btn-secondary" onClick={onCancel} disabled={busy}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={busy}>
          {busy && <span className="spinner" aria-hidden="true" />}
          {busy ? 'Saving…' : payment ? 'Save changes' : 'Record payment'}
        </button>
      </div>
    </form>
  )
}
