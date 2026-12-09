import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { errorMessage } from '../../api/client'
import { useDeleteTaxRate, useSaveTaxRate, useTaxRates, useUpdateTaxRate } from '../../hooks/useSettings'
import type { TaxRate } from '../../types/api'
import { applyFieldErrors } from '../../utils/formErrors'
import { bpsToPercent, percentToBps } from '../../utils/lineItems'
import { SettingsTabs } from './SettingsTabs'

interface RateValues {
  name: string
  rate_bps: string // typed as a percentage; converted to basis points on save
}

function RateForm({ rate, onDone }: { rate: TaxRate | null; onDone: () => void }) {
  const save = useSaveTaxRate(rate?.id)
  const [formError, setFormError] = useState<string | null>(null)
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<RateValues>({
    defaultValues: { name: rate?.name ?? '', rate_bps: rate ? bpsToPercent(rate.rate_bps) : '' },
  })

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    try {
      await save.mutateAsync({ name: values.name.trim(), rate_bps: percentToBps(values.rate_bps) ?? 0 })
      onDone()
    } catch (error) {
      if (!applyFieldErrors(error, setError, ['name', 'rate_bps'] as const)) setFormError(errorMessage(error))
    }
  })

  return (
    <form className="inline-form rate-form" onSubmit={onSubmit} noValidate>
      {formError && <p className="form-error">{formError}</p>}
      <label className="field">
        <span>Name</span>
        <input
          autoFocus
          placeholder="e.g. IGST 18%"
          maxLength={50}
          aria-invalid={!!errors.name}
          {...register('name', { validate: (v) => !!v.trim() || 'Enter a name.' })}
        />
        {errors.name && <small className="field-error">{errors.name.message}</small>}
      </label>
      <label className="field">
        <span>Rate (%)</span>
        <input
          inputMode="decimal"
          placeholder="18"
          aria-invalid={!!errors.rate_bps}
          {...register('rate_bps', {
            validate: (v) => (v.trim() !== '' && percentToBps(v) !== null) || 'Enter 0–100, max 2 decimals.',
          })}
        />
        {errors.rate_bps && <small className="field-error">{errors.rate_bps.message}</small>}
      </label>
      <div className="form-actions">
        <button type="button" className="btn-secondary" onClick={onDone} disabled={isSubmitting}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {rate ? 'Save' : 'Add rate'}
        </button>
      </div>
    </form>
  )
}

/** /settings/tax-rates */
export default function TaxRatesPage() {
  const { data: rates, isPending, isError, error } = useTaxRates(true)
  const remove = useDeleteTaxRate()
  const update = useUpdateTaxRate()
  const [editing, setEditing] = useState<TaxRate | 'new' | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  const run = async (work: () => Promise<unknown>) => {
    setActionError(null)
    try {
      await work()
    } catch (err) {
      setActionError(errorMessage(err))
    }
  }

  return (
    <>
      <SettingsTabs />
      <div className="page-header">
        <div>
          <h1>Tax rates</h1>
          <p className="muted">The GST rates offered on invoice and estimate lines.</p>
        </div>
        {editing === null && (
          <button type="button" className="btn-primary" onClick={() => setEditing('new')}>
            Add Tax Rate
          </button>
        )}
      </div>
      {editing === 'new' && <RateForm rate={null} onDone={() => setEditing(null)} />}
      {actionError && (
        <p className="form-error" role="alert">
          {actionError}
        </p>
      )}
      {isPending ? (
        <p className="muted">Loading…</p>
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : (
        <div className="table-wrap">
          <table className="table rates-table">
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col" className="num">Rate</th>
                <th scope="col">Default</th>
                <th scope="col">Active</th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rates.map((rate) =>
                editing !== 'new' && editing?.id === rate.id ? (
                  <tr key={rate.id}>
                    <td colSpan={5}>
                      <RateForm rate={rate} onDone={() => setEditing(null)} />
                    </td>
                  </tr>
                ) : (
                  <tr key={rate.id} className={rate.is_active ? undefined : 'row-inactive'}>
                    <td>{rate.name}</td>
                    <td className="num">{bpsToPercent(rate.rate_bps)}%</td>
                    <td>{rate.is_default ? <span className="badge status-paid">Default</span> : null}</td>
                    <td>{rate.is_active ? 'Yes' : <span className="muted">No</span>}</td>
                    <td>
                      <div className="action-links">
                      <button type="button" className="btn-link" onClick={() => setEditing(rate)}>
                        Edit
                      </button>
                      {rate.is_active && !rate.is_default && (
                        <button
                          type="button"
                          className="btn-link"
                          disabled={update.isPending}
                          onClick={() => run(() => update.mutateAsync({ id: rate.id, input: { is_default: true } }))}
                        >
                          Make default
                        </button>
                      )}
                      {rate.is_active ? (
                        <span title={rate.is_default ? "The default rate can't be deactivated." : undefined}>
                          <button
                            type="button"
                            className="btn-link danger"
                            disabled={rate.is_default || remove.isPending}
                            onClick={() => run(() => remove.mutateAsync(rate.id))}
                          >
                            Deactivate
                          </button>
                        </span>
                      ) : (
                        <button
                          type="button"
                          className="btn-link"
                          disabled={update.isPending}
                          onClick={() => run(() => update.mutateAsync({ id: rate.id, input: { is_active: true } }))}
                        >
                          Activate
                        </button>
                      )}
                      </div>
                    </td>
                  </tr>
                ),
              )}
            </tbody>
          </table>
        </div>
      )}
    </>
  )
}
