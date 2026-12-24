import { useState, type CSSProperties } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import { Link } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { useUpdateSettings, useWorkspaceSettings } from '../../hooks/useSettings'
import type { WorkspaceSettings } from '../../types/api'
import { maxLength, validateEmail, validatePhone } from '../../utils/validators'
import { applySettingsErrors } from './useSettingsForm'
import { PageSkeleton } from '../../components/ui/Skeleton'
import '../../styles/pages/letterhead.css'

const FIELDS = [
  'letterhead_tagline',
  'letterhead_address',
  'letterhead_phone',
  'letterhead_email',
  'letterhead_website',
  'letterhead_color',
  'letterhead_footer',
] as const
type InvoiceSettingsValues = Pick<WorkspaceSettings, (typeof FIELDS)[number]>

const DEFAULT_COLOR = '#1a56db'
const HEX_RE = /^#[0-9a-fA-F]{6}$/

/** White or near-black text on the accent, the same rule the PDF uses (services/pdf.py). */
function textOn(hex: string): string {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
  return 0.2126 * r + 0.7152 * g + 0.0722 * b < 0.6 ? '#ffffff' : '#111827'
}

/** The company-profile address as the PDF prints it when no Invoice settings address is set. */
function profileAddress(s: WorkspaceSettings): string[] {
  let city = [s.city, s.state].filter(Boolean).join(', ')
  if (s.pincode) city = `${city} ${s.pincode}`.trim()
  const lines = [s.address_line1, s.address_line2, city].filter((line) => line.trim())
  if (!lines.length) return []
  const country = ['IN', 'INDIA'].includes(s.country.trim().toUpperCase()) ? 'India' : s.country
  return country.trim() ? [...lines, country] : lines
}

const validateWebsite = (v: string) =>
  !v.trim() || /^https?:\/\/[^\s.]+\.[^\s]+$/i.test(v.trim()) || 'Enter a full address such as https://example.com.'

const validateAddress = (v: string) =>
  v.split('\n').filter((line) => line.trim()).length <= 6 || 'Keep the address to 6 lines.'

/** A simple HTML mockup of the PDF's first page header, updated as you type. */
function InvoicePdfPreview({ settings, values }: { settings: WorkspaceSettings; values: InvoiceSettingsValues }) {
  const color = HEX_RE.test(values.letterhead_color) ? values.letterhead_color : DEFAULT_COLOR
  const accent = { '--lh-accent': color, '--lh-on-accent': textOn(color) } as CSSProperties
  const name = settings.legal_name || settings.name
  const address = values.letterhead_address.trim()
    ? values.letterhead_address.split('\n').filter((line) => line.trim())
    : profileAddress(settings)
  const ids = [settings.gstin && `GSTIN: ${settings.gstin}`, settings.pan && `PAN: ${settings.pan}`].filter(Boolean)
  const contact = [
    values.letterhead_phone.trim() || settings.phone,
    values.letterhead_email.trim() || settings.email,
    values.letterhead_website.trim() || settings.website,
  ].filter(Boolean)
  const logo = settings.logo_url

  return (
    <figure className="lh-preview" style={accent} aria-label="Invoice PDF preview">
      <div className="lh-page">
        <div className={logo ? 'lh-head lh-head-logo' : 'lh-head'}>
          {logo && <img className="lh-logo" src={logo} alt="" />}
          <div className="lh-business">
            <p className="lh-name">{name}</p>
            {settings.legal_name && settings.name !== settings.legal_name && <p className="lh-line">{settings.name}</p>}
            {values.letterhead_tagline.trim() && <p className="lh-tagline">{values.letterhead_tagline}</p>}
            <div className="lh-lines">
              {address.map((line, i) => (
                <p key={i}>{line}</p>
              ))}
              {ids.length > 0 && <p>{ids.join('  ·  ')}</p>}
              {contact.length > 0 && <p>{contact.join('  ·  ')}</p>}
            </div>
          </div>
        </div>
        <hr className="lh-rule" />
        <div className="lh-bar">
          <span>TAX INVOICE</span>
          <span className="lh-bar-number">INV-0001</span>
        </div>
        <div className="lh-table-head" aria-hidden="true">
          <span>#</span>
          <span>Description</span>
          <span>Qty</span>
          <span>Amount</span>
        </div>
        <div className="lh-table-row" aria-hidden="true">
          <span>1</span>
          <span>Consulting services</span>
          <span>1</span>
          <span>INR 10,000.00</span>
        </div>
        {values.letterhead_footer.trim() && <p className="lh-footer">{values.letterhead_footer}</p>}
      </div>
      <figcaption className="muted small">
        Preview only. Blank fields use your{' '}
        <Link to="/settings">Company profile</Link> details; the logo is set there too.
      </figcaption>
    </figure>
  )
}

function InvoiceSettingsForm({ settings }: { settings: WorkspaceSettings }) {
  const save = useUpdateSettings()
  const [formError, setFormError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const initial = Object.fromEntries(FIELDS.map((f) => [f, settings[f] ?? ''])) as InvoiceSettingsValues
  const {
    register,
    control,
    handleSubmit,
    setError,
    setValue,
    reset,
    formState: { errors, isSubmitting, isDirty },
  } = useForm<InvoiceSettingsValues>({ defaultValues: initial })
  const values = useWatch({ control }) as InvoiceSettingsValues
  const color = HEX_RE.test(values.letterhead_color ?? '') ? values.letterhead_color : DEFAULT_COLOR

  const onSubmit = handleSubmit(async (form) => {
    setFormError(null)
    setSaved(false)
    try {
      const updated = await save.mutateAsync(form)
      reset(Object.fromEntries(FIELDS.map((f) => [f, updated[f] ?? ''])) as InvoiceSettingsValues)
      setSaved(true)
    } catch (error) {
      setFormError(applySettingsErrors(error, setError, FIELDS))
    }
  })

  const fieldError = (name: (typeof FIELDS)[number]) =>
    errors[name] && <small className="field-error">{errors[name]?.message}</small>

  return (
    <div className="lh-layout">
      <form className="form-card settings-form" onSubmit={onSubmit} noValidate>
        {formError && (
          <p className="form-error" role="alert">
            {formError}
          </p>
        )}
        <label className="field">
          <span>Business name</span>
          <input value={settings.legal_name || settings.name} readOnly disabled />
          <small className="muted">
            From your <Link to="/settings">Company profile</Link>.
          </small>
        </label>
        <label className="field">
          <span>Tagline</span>
          <input
            placeholder="Bookkeeping that keeps up with you"
            aria-invalid={!!errors.letterhead_tagline}
            {...register('letterhead_tagline', { validate: maxLength(200) })}
          />
          {fieldError('letterhead_tagline')}
        </label>
        <label className="field">
          <span>Address</span>
          <textarea
            rows={4}
            placeholder={profileAddress(settings).join('\n') || '4th Floor, Prestige Tower\n12 MG Road\nBengaluru 560001'}
            aria-invalid={!!errors.letterhead_address}
            {...register('letterhead_address', { validate: validateAddress })}
          />
          {fieldError('letterhead_address')}
        </label>
        <div className="form-grid">
          <label className="field">
            <span>Phone</span>
            <input
              type="tel"
              placeholder={settings.phone || undefined}
              aria-invalid={!!errors.letterhead_phone}
              {...register('letterhead_phone', { validate: validatePhone })}
            />
            {fieldError('letterhead_phone')}
          </label>
          <label className="field">
            <span>Email</span>
            <input
              type="email"
              placeholder={settings.email || undefined}
              aria-invalid={!!errors.letterhead_email}
              {...register('letterhead_email', { validate: validateEmail })}
            />
            {fieldError('letterhead_email')}
          </label>
        </div>
        <label className="field">
          <span>Website</span>
          <input
            type="url"
            placeholder={settings.website || 'https://example.com'}
            aria-invalid={!!errors.letterhead_website}
            {...register('letterhead_website', { validate: validateWebsite })}
          />
          {fieldError('letterhead_website')}
        </label>
        <div className="field">
          <span id="lh-color-label">Primary color</span>
          <div className="lh-color">
            <input
              type="color"
              aria-labelledby="lh-color-label"
              value={color.toLowerCase()}
              onChange={(e) => setValue('letterhead_color', e.target.value, { shouldDirty: true, shouldValidate: true })}
            />
            <input
              aria-labelledby="lh-color-label"
              aria-invalid={!!errors.letterhead_color}
              spellCheck={false}
              {...register('letterhead_color', {
                validate: (v) => HEX_RE.test(v) || 'Use a hex color such as #1a56db.',
              })}
            />
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setValue('letterhead_color', DEFAULT_COLOR, { shouldDirty: true, shouldValidate: true })}
            >
              Reset
            </button>
          </div>
          {fieldError('letterhead_color')}
          <small className="muted">Used for the title bar and the table header on PDFs.</small>
        </div>
        <label className="field">
          <span>Footer text</span>
          <input
            placeholder="Thank you for your business!"
            aria-invalid={!!errors.letterhead_footer}
            {...register('letterhead_footer', { validate: maxLength(300) })}
          />
          {fieldError('letterhead_footer')}
          <small className="muted">Printed at the bottom of every page.</small>
        </label>
        <div className="form-actions">
          {saved && !isDirty && (
            <span className="save-state" role="status">
              Saved
            </span>
          )}
          <button type="submit" className="btn-primary" disabled={isSubmitting}>
            {isSubmitting ? 'Saving…' : 'Save changes'}
          </button>
        </div>
      </form>
      <InvoicePdfPreview settings={settings} values={{ ...initial, ...values }} />
    </div>
  )
}

/** /settings/invoice-settings (formerly Letterhead) — how invoice and estimate PDFs are branded:
 * header, accent color and footer. Stored in the workspace's letterhead_* fields. */
export default function InvoiceSettingsPage() {
  const { data: settings, isPending, isError, error } = useWorkspaceSettings()
  return (
    <>
      <div className="page-header">
        <div>
          <h1>Invoice settings</h1>
          <p className="muted">The header, accent color and footer on your invoice and estimate PDFs.</p>
        </div>
      </div>
      {isPending ? (
        <PageSkeleton variant="form" />
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : (
        <InvoiceSettingsForm key={settings.id} settings={settings} />
      )}
    </>
  )
}
