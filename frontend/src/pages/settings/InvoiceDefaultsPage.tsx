import { useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import { errorMessage } from '../../api/client'
import { useTaxRates, useUpdateSettings, useWorkspaceSettings } from '../../hooks/useSettings'
import type { WorkspaceSettings } from '../../types/api'
import { bpsToPercent, CURRENCIES } from '../../utils/lineItems'
import { SettingsTabs } from './SettingsTabs'
import { applySettingsErrors } from './useSettingsForm'

const TERMS = [
  ['', 'No default'],
  ['0', 'Due on Receipt'],
  ['7', 'Net 7'],
  ['15', 'Net 15'],
  ['30', 'Net 30'],
  ['45', 'Net 45'],
  ['60', 'Net 60'],
  ['custom', 'Custom…'],
] as const
const PRESET_DAYS = ['0', '7', '15', '30', '45', '60']

interface Values {
  invoice_prefix: string
  bill_prefix: string
  est_prefix: string
  next_invoice_number: string
  next_bill_number: string
  next_estimate_number: string
  default_currency: string
  terms_choice: string
  custom_terms_days: string
  default_tax_rate_bps: string
}

const API_FIELDS = [
  'invoice_prefix',
  'bill_prefix',
  'est_prefix',
  'next_invoice_number',
  'next_bill_number',
  'next_estimate_number',
  'default_currency',
  'default_tax_rate_bps',
] as const

const COUNTERS = [
  ['next_invoice_number', 'invoice_prefix', 'Next invoice number'],
  ['next_bill_number', 'bill_prefix', 'Next bill number'],
  ['next_estimate_number', 'est_prefix', 'Next estimate number'],
] as const

const PREFIX_RULE = (v: string) => /^[A-Za-z0-9-]{1,10}$/.test(v) || 'Use 1–10 letters, digits or hyphens.'
const preview = (prefix: string, number: string) =>
  `${prefix}${String(Math.max(1, Number(number) || 1)).padStart(4, '0')}`

function DefaultsForm({ settings }: { settings: WorkspaceSettings }) {
  const save = useUpdateSettings()
  const { data: rates } = useTaxRates()
  const [formError, setFormError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const termsDays = settings.default_payment_terms_days
  const {
    register,
    handleSubmit,
    setError,
    control,
    formState: { errors, isSubmitting },
  } = useForm<Values>({
    defaultValues: {
      invoice_prefix: settings.invoice_prefix,
      bill_prefix: settings.bill_prefix,
      est_prefix: settings.est_prefix,
      next_invoice_number: String(settings.next_invoice_number),
      next_bill_number: String(settings.next_bill_number),
      next_estimate_number: String(settings.next_estimate_number),
      default_currency: settings.default_currency,
      terms_choice: termsDays === null ? '' : PRESET_DAYS.includes(String(termsDays)) ? String(termsDays) : 'custom',
      custom_terms_days: termsDays === null ? '' : String(termsDays),
      default_tax_rate_bps: String(settings.default_tax_rate_bps),
    },
    mode: 'onChange',
  })
  const values = useWatch({ control })

  const onSubmit = handleSubmit(async (v) => {
    setFormError(null)
    setSaved(false)
    const terms = v.terms_choice === '' ? null : Number(v.terms_choice === 'custom' ? v.custom_terms_days : v.terms_choice)
    try {
      await save.mutateAsync({
        invoice_prefix: v.invoice_prefix.trim(),
        bill_prefix: v.bill_prefix.trim(),
        est_prefix: v.est_prefix.trim(),
        next_invoice_number: Number(v.next_invoice_number),
        next_bill_number: Number(v.next_bill_number),
        next_estimate_number: Number(v.next_estimate_number),
        default_currency: v.default_currency,
        default_payment_terms_days: terms,
        default_tax_rate_bps: Number(v.default_tax_rate_bps),
      })
      setSaved(true)
    } catch (error) {
      setFormError(applySettingsErrors(error, setError, [...API_FIELDS, 'custom_terms_days']))
    }
  })

  return (
    <form className="form-card settings-form" onSubmit={onSubmit} noValidate>
      {formError && (
        <p className="form-error" role="alert">
          {formError}
        </p>
      )}
      <h2 className="section-title">Numbering</h2>
      <div className="form-grid">
        {COUNTERS.map(([counter, prefix, label]) => {
          const current = settings[counter]
          return (
            <div key={counter} className="numbering-group">
              <label className="field">
                <span>{prefix === 'invoice_prefix' ? 'Invoice prefix' : prefix === 'bill_prefix' ? 'Bill prefix' : 'Estimate prefix'}</span>
                <input maxLength={10} aria-invalid={!!errors[prefix]} {...register(prefix, { validate: PREFIX_RULE })} />
                {errors[prefix] && <small className="field-error">{errors[prefix]?.message}</small>}
              </label>
              <label className="field">
                <span>{label}</span>
                <input
                  type="number"
                  min={current}
                  step={1}
                  aria-invalid={!!errors[counter]}
                  {...register(counter, {
                    validate: (v) => {
                      const n = Number(v)
                      if (!Number.isInteger(n) || n < 1) return 'Enter a whole number of 1 or more.'
                      if (n < current) return `Cannot decrease ${label.toLowerCase().replace('next ', '')} (currently ${current}).`
                      return true
                    },
                  })}
                />
                {errors[counter] ? (
                  <small className="field-error">{errors[counter]?.message}</small>
                ) : (
                  <small className="muted">
                    Next: <strong>{preview(values[prefix] ?? '', values[counter] ?? '1')}</strong>
                  </small>
                )}
              </label>
            </div>
          )
        })}
      </div>

      <h2 className="section-title">Defaults</h2>
      <div className="form-grid">
        <label className="field">
          <span>Default currency</span>
          <select {...register('default_currency')}>
            {CURRENCIES.map((code) => (
              <option key={code} value={code}>
                {code}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Default payment terms</span>
          <select {...register('terms_choice')}>
            {TERMS.map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
          <small className="muted">Pre-fills the due date on new manual invoices.</small>
        </label>
        {values.terms_choice === 'custom' && (
          <label className="field">
            <span>Custom terms (days)</span>
            <input
              type="number"
              min={0}
              max={365}
              aria-invalid={!!errors.custom_terms_days}
              {...register('custom_terms_days', {
                validate: (v) => {
                  const n = Number(v)
                  return (v !== '' && Number.isInteger(n) && n >= 0 && n <= 365) || 'Enter 0–365 days.'
                },
              })}
            />
            {errors.custom_terms_days && <small className="field-error">{errors.custom_terms_days.message}</small>}
          </label>
        )}
        <label className="field">
          <span>Default tax rate</span>
          <select aria-invalid={!!errors.default_tax_rate_bps} {...register('default_tax_rate_bps')}>
            {(rates ?? []).map((rate) => (
              <option key={rate.id} value={rate.rate_bps}>
                {rate.name} ({bpsToPercent(rate.rate_bps)}%)
              </option>
            ))}
          </select>
          {errors.default_tax_rate_bps ? (
            <small className="field-error">{errors.default_tax_rate_bps.message}</small>
          ) : (
            <small className="muted">Used for new invoice and estimate lines.</small>
          )}
        </label>
      </div>

      <div className="form-actions">
        {saved && (
          <span className="save-state" role="status">
            Saved
          </span>
        )}
        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {isSubmitting ? 'Saving…' : 'Save changes'}
        </button>
      </div>
    </form>
  )
}

/** /settings/invoice-defaults */
export default function InvoiceDefaultsPage() {
  const { data: settings, isPending, isError, error } = useWorkspaceSettings()
  return (
    <>
      <SettingsTabs />
      <div className="page-header">
        <div>
          <h1>Invoice defaults</h1>
          <p className="muted">Numbering and defaults for new invoices, bills and estimates.</p>
        </div>
      </div>
      {isPending ? (
        <p className="muted">Loading…</p>
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : (
        <DefaultsForm key={settings.id} settings={settings} />
      )}
    </>
  )
}
