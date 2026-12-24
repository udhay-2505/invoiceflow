import axios from 'axios'
import { useRef, useState, type DragEvent } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import { errorMessage } from '../../api/client'
import { useDeleteLogo, useUpdateSettings, useUploadLogo, useWorkspaceSettings } from '../../hooks/useSettings'
import type { ApiErrorBody, WorkspaceSettings } from '../../types/api'
import { maxLength, validateEmail, validateGstin, validateIfsc, validatePan, validatePhone } from '../../utils/validators'
import { applySettingsErrors } from './useSettingsForm'
import { PageSkeleton } from '../../components/ui/Skeleton'

const MAX_LOGO_BYTES = 2 * 1024 * 1024
const LOGO_TYPES = ['image/jpeg', 'image/png', 'image/webp']

const FIELDS = [
  'name',
  'legal_name',
  'gstin',
  'pan',
  'website',
  'phone',
  'email',
  'address_line1',
  'address_line2',
  'city',
  'state',
  'pincode',
  'country',
  'bank_account_name',
  'bank_account_number',
  'bank_account_type',
  'bank_ifsc',
  'bank_address',
  'terms_and_conditions',
] as const
type ProfileValues = Pick<WorkspaceSettings, (typeof FIELDS)[number]>

function LogoUploader({ logoUrl }: { logoUrl: string | null }) {
  const upload = useUploadLogo()
  const remove = useDeleteLogo()
  const inputRef = useRef<HTMLInputElement>(null)
  const [dragging, setDragging] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const busy = upload.isPending || remove.isPending

  const send = async (file: File | undefined) => {
    if (!file || busy) return
    setProblem(null)
    if (!LOGO_TYPES.includes(file.type)) return setProblem('Use a JPG, PNG or WebP image.')
    if (file.size > MAX_LOGO_BYTES) return setProblem('The logo must be 2 MB or smaller.')
    try {
      await upload.mutateAsync(file)
    } catch (error) {
      // The server's reason (size, type, unreadable image) arrives as a field error on "logo".
      const reason = axios.isAxiosError<ApiErrorBody>(error)
        ? error.response?.data?.error?.fields?.logo?.join(' ')
        : undefined
      setProblem(reason ?? errorMessage(error))
    }
  }

  const onDrop = (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setDragging(false)
    void send(event.dataTransfer.files[0])
  }

  return (
    <div className="logo-uploader">
      <div className="logo-preview" aria-live="polite">
        {logoUrl ? <img src={logoUrl} alt="Current logo" /> : <span className="muted small">No logo</span>}
      </div>
      <div className="logo-actions">
        <div
          className={`dropzone dropzone-compact${dragging ? ' dropzone-active' : ''}`}
          role="button"
          tabIndex={0}
          aria-disabled={busy}
          aria-describedby="logo-help"
          onClick={() => !busy && inputRef.current?.click()}
          onKeyDown={(e) => {
            if ((e.key === 'Enter' || e.key === ' ') && !busy) {
              e.preventDefault()
              inputRef.current?.click()
            }
          }}
          onDragOver={(e) => {
            e.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
        >
          <strong>{busy && upload.isPending ? 'Uploading…' : 'Drop a logo here or click to choose'}</strong>
          <span id="logo-help" className="muted small">
            JPG, PNG or WebP · up to 2 MB · shown on PDFs and the estimate portal
          </span>
        </div>
        <input
          ref={inputRef}
          type="file"
          accept="image/jpeg,image/png,image/webp,.jpg,.jpeg,.png,.webp"
          hidden
          onChange={(e) => {
            void send(e.target.files?.[0])
            e.target.value = ''
          }}
        />
        {logoUrl && (
          <button
            type="button"
            className="btn-link danger"
            disabled={busy}
            onClick={async () => {
              setProblem(null)
              try {
                await remove.mutateAsync()
              } catch (error) {
                setProblem(errorMessage(error))
              }
            }}
          >
            Remove logo
          </button>
        )}
        {problem && (
          <small className="field-error" role="alert">
            {problem}
          </small>
        )}
      </div>
    </div>
  )
}

function ProfileForm({ settings }: { settings: WorkspaceSettings }) {
  const save = useUpdateSettings()
  const [formError, setFormError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const {
    register,
    handleSubmit,
    setError,
    control,
    formState: { errors, isSubmitting, isDirty },
    reset,
  } = useForm<ProfileValues>({
    defaultValues: Object.fromEntries(FIELDS.map((f) => [f, settings[f] ?? ''])) as ProfileValues,
    mode: 'onBlur',
  })
  const country = useWatch({ control, name: 'country' })

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    setSaved(false)
    try {
      const updated = await save.mutateAsync(values)
      reset(Object.fromEntries(FIELDS.map((f) => [f, updated[f] ?? ''])) as ProfileValues)
      setSaved(true)
    } catch (error) {
      setFormError(applySettingsErrors(error, setError, FIELDS))
    }
  })

  const text = (name: (typeof FIELDS)[number], label: string, rules: object = {}, extra: object = {}) => (
    <label className="field">
      <span>{label}</span>
      <input aria-invalid={!!errors[name]} {...extra} {...register(name, rules)} />
      {errors[name] && <small className="field-error">{errors[name]?.message}</small>}
    </label>
  )

  const area = (name: (typeof FIELDS)[number], label: string, rows: number, rules: object, hint?: string) => (
    <label className="field">
      <span>{label}</span>
      <textarea rows={rows} aria-invalid={!!errors[name]} {...register(name, rules)} />
      {hint && <small className="muted">{hint}</small>}
      {errors[name] && <small className="field-error">{errors[name]?.message}</small>}
    </label>
  )

  return (
    <form className="form-card settings-form" onSubmit={onSubmit} noValidate>
      {formError && (
        <p className="form-error" role="alert">
          {formError}
        </p>
      )}
      <h2 className="section-title">Company</h2>
      <div className="form-grid">
        {text('name', 'Company name *', {
          validate: (v: string) => (v.trim() ? maxLength(255)(v) : 'Enter the company name.'),
        })}
        {text('legal_name', 'Legal name', { validate: maxLength(255) })}
        {text('gstin', 'GSTIN', { validate: validateGstin }, { placeholder: '27AAPFU0939F1ZV', autoCapitalize: 'characters' })}
        {text('pan', 'PAN', { validate: validatePan }, { placeholder: 'AAPFU0939F', autoCapitalize: 'characters' })}
        {text('website', 'Website', { validate: maxLength(255) }, { placeholder: 'https://example.com' })}
        {text('phone', 'Phone', { validate: validatePhone }, { type: 'tel' })}
        {text('email', 'Email', { validate: validateEmail }, { type: 'email' })}
      </div>
      <h2 className="section-title">Address</h2>
      <div className="form-grid">
        {text('address_line1', 'Address line 1', { validate: maxLength(255) })}
        {text('address_line2', 'Address line 2', { validate: maxLength(255) })}
        {text('city', 'City', { validate: maxLength(100) })}
        {text('state', 'State', { validate: maxLength(100) })}
        {text(
          'pincode',
          'Pincode',
          {
            validate: (v: string) =>
              !v.trim() || !['IN', 'INDIA'].includes((country ?? '').trim().toUpperCase()) || /^\d{6}$/.test(v.trim())
                ? true
                : 'An Indian pincode has 6 digits.',
          },
          { inputMode: 'numeric' },
        )}
        {text('country', 'Country', { validate: maxLength(100) }, { placeholder: 'IN' })}
      </div>
      <h2 className="section-title">Bank details</h2>
      <p className="muted settings-hint">
        Filled in on new shipping invoices; you can change them on each invoice, and each invoice keeps its own copy.
      </p>
      <div className="form-grid">
        {text('bank_account_name', 'Account name', { validate: maxLength(200) })}
        {text('bank_account_number', 'Account number', { validate: maxLength(50) }, { inputMode: 'numeric' })}
        {text('bank_account_type', 'Account type', { validate: maxLength(50) }, { placeholder: 'e.g. Current' })}
        {text('bank_ifsc', 'IFSC', { validate: validateIfsc }, { placeholder: 'HDFC0001234', autoCapitalize: 'characters' })}
      </div>
      {area('bank_address', 'Bank address', 2, {
        validate: (v: string) => (v.split('\n').length > 6 ? 'Keep the bank address to 6 lines.' : true),
      })}
      <h2 className="section-title">Terms &amp; conditions</h2>
      {area(
        'terms_and_conditions',
        'Terms printed on shipping invoices',
        4,
        {
          validate: (v: string) =>
            v.length > 3000 ? 'Keep it under 3000 characters.' : v.split('\n').length > 20 ? 'Keep it to 20 lines.' : true,
        },
        'One term per line, numbered as you want it printed. Leave empty to print none.',
      )}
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
  )
}

/** /settings — company profile and branding. */
export default function CompanyProfilePage() {
  const { data: settings, isPending, isError, error } = useWorkspaceSettings()
  return (
    <>
      <div className="page-header">
        <div>
          <h1>Company profile</h1>
          <p className="muted">Your business details, shown on invoice and estimate PDFs and the client portal.</p>
        </div>
      </div>
      {isPending ? (
        <PageSkeleton variant="form" />
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : (
        <>
          <section className="card settings-card" aria-labelledby="logo-heading">
            <h2 id="logo-heading">Logo</h2>
            <LogoUploader logoUrl={settings.logo_url} />
          </section>
          <ProfileForm key={settings.id} settings={settings} />
        </>
      )}
    </>
  )
}
