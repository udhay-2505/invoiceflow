import { useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import { errorMessage } from '../../api/client'
import { useSaveGoal } from '../../hooks/useGoals'
import type { FinancialGoal, GoalInput, GoalPeriod, GoalType } from '../../types/reports'
import { isoDate } from '../../utils/dates'
import { applyFieldErrors } from '../../utils/formErrors'
import { GOAL_TYPES, PERIOD_LABELS, periodDates, suggestLabel, unitOf } from './goalLabels'

const NUMBER_RE = /^\d+(\.\d{1,2})?$/
const WHOLE_RE = /^\d+$/

function clean(value: string): string {
  return value.replace(/[,\s₹%]/g, '')
}

/** Add a goal, or (given `goal`) edit its label and target: type, period and dates are
 * fixed once a goal is set. */
export function GoalForm({ goal, onDone }: { goal?: FinancialGoal; onDone: () => void }) {
  const save = useSaveGoal(goal?.id)
  const [formError, setFormError] = useState<string | null>(null)
  const [today] = useState(() => isoDate(new Date()))
  const [labelEdited, setLabelEdited] = useState(!!goal)
  const initialType: GoalType = goal?.goal_type ?? 'monthly_revenue'
  const initialDates = periodDates('monthly', today)
  const {
    register,
    handleSubmit,
    control,
    setValue,
    getValues,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<GoalInput>({
    defaultValues: goal
      ? {
          goal_type: goal.goal_type,
          label: goal.label,
          target_value: goal.target_value.replace(/\.00$/, ''),
          period: goal.period,
          start_date: goal.start_date,
          end_date: goal.end_date,
        }
      : {
          goal_type: initialType,
          label: suggestLabel(initialType, '', initialDates.start_date),
          target_value: '',
          period: 'monthly',
          ...initialDates,
        },
  })
  const goalType = useWatch({ control, name: 'goal_type' })
  const unit = unitOf(goalType)

  const relabel = () => {
    if (labelEdited) return
    const v = getValues()
    setValue('label', suggestLabel(v.goal_type, v.target_value, v.start_date))
  }
  const choosePeriod = (period: GoalPeriod) => {
    setValue('period', period)
    const dates = periodDates(period, today)
    setValue('start_date', dates.start_date)
    setValue('end_date', dates.end_date)
    relabel()
  }

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    try {
      await save.mutateAsync({ ...values, target_value: clean(values.target_value) })
      onDone()
    } catch (error) {
      const fields = ['goal_type', 'label', 'target_value', 'period', 'start_date', 'end_date'] as const
      if (!applyFieldErrors(error, setError, fields)) setFormError(errorMessage(error))
    }
  })

  const targetLabel = unit === 'basis_points' ? 'Target (% paid on time)' : unit === 'count' ? 'Target (new clients)' : 'Target (₹)'
  return (
    <form className="form-card goal-form" onSubmit={onSubmit} noValidate>
      {formError && <p className="form-error">{formError}</p>}
      <label className="field">
        <span>Goal type</span>
        <select
          disabled={!!goal}
          {...register('goal_type', {
            onChange: (e) => {
              const type = GOAL_TYPES.find((t) => t.value === e.target.value)!
              choosePeriod(type.period)
            },
          })}
        >
          {GOAL_TYPES.map((t) => (
            <option key={t.value} value={t.value}>
              {t.label}
            </option>
          ))}
        </select>
      </label>

      <label className="field">
        <span>{targetLabel}</span>
        <input
          inputMode="decimal"
          placeholder={unit === 'basis_points' ? '95' : unit === 'count' ? '3' : '500000'}
          aria-invalid={!!errors.target_value}
          {...register('target_value', {
            required: 'Enter a target.',
            validate: (v) => {
              const value = clean(v)
              if (unit === 'count') return (WHOLE_RE.test(value) && Number(value) > 0) || 'Enter a whole number above 0.'
              if (!NUMBER_RE.test(value) || Number(value) <= 0) return 'Enter a number above 0.'
              if (unit === 'basis_points' && Number(value) > 100) return 'Enter a percentage up to 100.'
              return true
            },
            onChange: relabel,
          })}
        />
        {errors.target_value && <small className="field-error">{errors.target_value.message}</small>}
      </label>

      <label className="field">
        <span>Label</span>
        <input
          aria-invalid={!!errors.label}
          {...register('label', {
            required: 'Enter a label.',
            maxLength: { value: 255, message: 'Up to 255 characters.' },
            onChange: () => setLabelEdited(true),
          })}
        />
        {errors.label && <small className="field-error">{errors.label.message}</small>}
      </label>

      {!goal && (
        <>
          <label className="field">
            <span>Period</span>
            <select {...register('period', { onChange: (e) => choosePeriod(e.target.value as GoalPeriod) })}>
              {Object.entries(PERIOD_LABELS).map(([value, label]) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <div className="goal-form-dates">
            <label className="field">
              <span>Start date</span>
              <input type="date" aria-invalid={!!errors.start_date} {...register('start_date', { required: 'Required.' })} />
              {errors.start_date && <small className="field-error">{errors.start_date.message}</small>}
            </label>
            <label className="field">
              <span>End date</span>
              <input
                type="date"
                aria-invalid={!!errors.end_date}
                {...register('end_date', {
                  required: 'Required.',
                  validate: (v) => v > getValues('start_date') || 'Must be after the start date.',
                })}
              />
              {errors.end_date && <small className="field-error">{errors.end_date.message}</small>}
            </label>
          </div>
        </>
      )}

      <div className="form-actions">
        <button type="button" className="btn-secondary" onClick={onDone}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {isSubmitting ? 'Saving…' : goal ? 'Save goal' : 'Add goal'}
        </button>
      </div>
    </form>
  )
}
