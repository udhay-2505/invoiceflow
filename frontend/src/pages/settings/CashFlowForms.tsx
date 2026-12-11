import { useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import { errorMessage } from '../../api/client'
import { useSaveRecurringItem, useSetOpeningBalance } from '../../hooks/useCashflow'
import type { CashDirection, CashFrequency, OpeningBalance, RecurringCashItem } from '../../types/reports'
import { isoDate } from '../../utils/dates'
import { applyFieldErrors } from '../../utils/formErrors'
import { FREQUENCY_LABELS } from './cashFlowLabels'

const AMOUNT_RE = /^\d+(\.\d{1,2})?$/
const SIGNED_AMOUNT_RE = /^-?\d+(\.\d{1,2})?$/

function cleanAmount(value: string): string {
  return value.replace(/[,\s₹]/g, '')
}

interface BalanceValues {
  balance: string
  as_of_date: string
}

/** Bank balance at the end of a date (may be negative: overdraft). */
export function OpeningBalanceForm({ current, onDone }: { current?: OpeningBalance; onDone?: () => void }) {
  const save = useSetOpeningBalance()
  const [formError, setFormError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const [today] = useState(() => isoDate(new Date()))
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<BalanceValues>({
    defaultValues: {
      balance: current?.updated_at ? current.balance : '',
      as_of_date: today,
    },
  })

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    setSaved(false)
    try {
      await save.mutateAsync({ balance: cleanAmount(values.balance), asOfDate: values.as_of_date })
      setSaved(true)
      onDone?.()
    } catch (error) {
      if (!applyFieldErrors(error, setError, ['balance', 'as_of_date'] as const)) setFormError(errorMessage(error))
    }
  })

  return (
    <form className="inline-form cash-balance-form" onSubmit={onSubmit} noValidate>
      {formError && <p className="form-error">{formError}</p>}
      <label className="field">
        <span>Cash balance (₹)</span>
        <input
          inputMode="decimal"
          placeholder="150000.00"
          aria-invalid={!!errors.balance}
          {...register('balance', {
            validate: (v) => SIGNED_AMOUNT_RE.test(cleanAmount(v)) || 'Enter an amount, e.g. 150000.00 (negative if overdrawn).',
          })}
        />
        {errors.balance && <small className="field-error">{errors.balance.message}</small>}
      </label>
      <label className="field">
        <span>As of (end of day)</span>
        <input
          type="date"
          max={today}
          aria-invalid={!!errors.as_of_date}
          {...register('as_of_date', {
            validate: (v) => (!!v && v <= today) || "Choose a date that isn't in the future.",
          })}
        />
        {errors.as_of_date && <small className="field-error">{errors.as_of_date.message}</small>}
      </label>
      <div className="form-actions">
        {saved && !onDone && (
          <span className="muted small" role="status">
            Saved
          </span>
        )}
        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {isSubmitting ? 'Saving…' : 'Save balance'}
        </button>
      </div>
      <p className="muted small">
        Your bank balance at the end of that day. Payments recorded after it are added or subtracted automatically.
      </p>
    </form>
  )
}

interface ItemValues {
  label: string
  amount: string
  direction: CashDirection
  frequency: CashFrequency
  day_of_month: string
}

export function RecurringItemForm({ item, onDone }: { item: RecurringCashItem | null; onDone: () => void }) {
  const save = useSaveRecurringItem(item?.id)
  const [formError, setFormError] = useState<string | null>(null)
  const {
    register,
    handleSubmit,
    setError,
    control,
    setValue,
    formState: { errors, isSubmitting },
  } = useForm<ItemValues>({
    defaultValues: {
      label: item?.label ?? '',
      amount: item?.amount ?? '',
      direction: item?.direction ?? 'out',
      frequency: item?.frequency ?? 'monthly',
      day_of_month: item?.day_of_month ? String(item.day_of_month) : '1',
    },
  })
  const frequency = useWatch({ control, name: 'frequency' })
  const direction = useWatch({ control, name: 'direction' })
  const needsDay = frequency !== 'weekly'

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    try {
      await save.mutateAsync({
        label: values.label.trim(),
        amount: cleanAmount(values.amount),
        direction: values.direction,
        frequency: values.frequency,
        day_of_month: needsDay ? Number(values.day_of_month) : null,
      })
      onDone()
    } catch (error) {
      if (!applyFieldErrors(error, setError, ['label', 'amount', 'direction', 'frequency', 'day_of_month'] as const))
        setFormError(errorMessage(error))
    }
  })

  return (
    <form className="inline-form recurring-form" onSubmit={onSubmit} noValidate>
      {formError && <p className="form-error">{formError}</p>}
      <label className="field">
        <span>Label</span>
        <input
          autoFocus
          placeholder="e.g. Office Rent"
          maxLength={255}
          aria-invalid={!!errors.label}
          {...register('label', { validate: (v) => !!v.trim() || 'Enter a label.' })}
        />
        {errors.label && <small className="field-error">{errors.label.message}</small>}
      </label>
      <label className="field">
        <span>Amount (₹)</span>
        <input
          inputMode="decimal"
          placeholder="25000"
          aria-invalid={!!errors.amount}
          {...register('amount', {
            validate: (v) =>
              (AMOUNT_RE.test(cleanAmount(v)) && Number(cleanAmount(v)) > 0) || 'Enter an amount above zero.',
          })}
        />
        {errors.amount && <small className="field-error">{errors.amount.message}</small>}
      </label>
      <div className="field">
        <span id="direction-label">Direction</span>
        <div className="segmented" role="group" aria-labelledby="direction-label">
          {(['in', 'out'] as const).map((d) => (
            <button key={d} type="button" aria-pressed={direction === d} onClick={() => setValue('direction', d)}>
              {d === 'in' ? 'Money in' : 'Money out'}
            </button>
          ))}
        </div>
      </div>
      <label className="field">
        <span>Frequency</span>
        <select {...register('frequency')}>
          {(Object.keys(FREQUENCY_LABELS) as CashFrequency[]).map((f) => (
            <option key={f} value={f}>
              {FREQUENCY_LABELS[f]}
            </option>
          ))}
        </select>
      </label>
      {needsDay && (
        <label className="field">
          <span>Day of month</span>
          <select aria-invalid={!!errors.day_of_month} {...register('day_of_month')}>
            {Array.from({ length: 28 }, (_, i) => (
              <option key={i + 1} value={i + 1}>
                {i + 1}
              </option>
            ))}
          </select>
          {errors.day_of_month && <small className="field-error">{errors.day_of_month.message}</small>}
        </label>
      )}
      <div className="form-actions">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={isSubmitting}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {item ? 'Save' : 'Add item'}
        </button>
      </div>
    </form>
  )
}
