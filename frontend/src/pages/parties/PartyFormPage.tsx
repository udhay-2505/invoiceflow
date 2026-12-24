import axios from 'axios'
import { useEffect, useState, type InputHTMLAttributes } from 'react'
import {
  useForm,
  useWatch,
  type FieldError,
  type RegisterOptions,
  type UseFormRegister,
} from 'react-hook-form'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import type { PartyInput } from '../../api/parties'
import { errorMessage } from '../../api/client'
import { useCustomFields } from '../../hooks/useCustomFields'
import { useCustomTypes, useParty, useSaveParty } from '../../hooks/useParties'
import type { ApiErrorBody, CustomFieldDefinition, Party, PartyType } from '../../types/api'
import {
  customFieldValidator,
  FORMAT_PLACEHOLDERS,
  maxLength,
  type Validator,
  validateBankAccount,
  validateEmail,
  validateGstin,
  validatePan,
  validatePhone,
} from '../../utils/validators'
import { PARTY_TYPE_LABELS } from './labels'
import { PageSkeleton } from '../../components/ui/Skeleton'

interface FormValues {
  type: PartyType
  custom_type: string
  display_name: string
  company_name: string
  contact_person: string
  email: string
  phone: string
  billing_address: string
  gstin: string
  pan: string
  bank_account_number: string
  notes: string
  /** Custom field values keyed by definition id. */
  custom: Record<string, string>
}

const STANDARD_FIELDS = [
  'type',
  'custom_type',
  'display_name',
  'company_name',
  'contact_person',
  'email',
  'phone',
  'billing_address',
  'gstin',
  'pan',
  'bank_account_number',
  'notes',
] as const
type StandardField = (typeof STANDARD_FIELDS)[number]

function toFormValues(party?: Party): FormValues {
  return {
    type: party?.type ?? 'customer',
    custom_type: party?.custom_type ?? '',
    display_name: party?.display_name ?? '',
    company_name: party?.company_name ?? '',
    contact_person: party?.contact_person ?? '',
    email: party?.email ?? '',
    phone: party?.phone ?? '',
    billing_address: party?.billing_address ?? '',
    gstin: party?.gstin ?? '',
    pan: party?.pan ?? '',
    bank_account_number: party?.bank_account_number ?? '',
    notes: party?.notes ?? '',
    custom: Object.fromEntries(
      (party?.custom_values ?? []).map((v) => [v.definition_id, v.value_text]),
    ),
  }
}

function ErrorText({ error, id }: { error?: FieldError; id: string }) {
  return error ? (
    <small className="field-error" id={id} role="alert">
      {error.message}
    </small>
  ) : null
}

function CustomFieldInput({
  definition,
  register,
  invalid,
}: {
  definition: CustomFieldDefinition
  register: UseFormRegister<FormValues>
  invalid: boolean
}) {
  const name = `custom.${definition.id}` as const
  const field = register(name, { validate: customFieldValidator(definition) })
  const common = {
    'aria-invalid': invalid,
    'aria-describedby': invalid ? `${name}-error` : undefined,
    'aria-required': definition.is_required,
  }
  const placeholder = FORMAT_PLACEHOLDERS[definition.format]

  if (definition.field_type === 'dropdown') {
    return (
      <select {...common} {...field}>
        <option value="">—</option>
        {(definition.dropdown_options ?? []).map((option) => (
          <option key={option} value={option}>
            {option}
          </option>
        ))}
      </select>
    )
  }
  if (definition.field_type === 'date') return <input type="date" {...common} {...field} />
  if (definition.field_type === 'number') {
    // Text + inputMode so invalid input stays visible to validate (a number input
    // silently reports '' for it) and Indian digit grouping like 1,50,000 is allowed.
    return (
      <input
        type="text"
        inputMode="decimal"
        placeholder={placeholder}
        {...common}
        {...field}
      />
    )
  }
  const typeAttr = definition.format === 'email' ? 'email' : definition.format === 'phone' ? 'tel' : 'text'
  return (
    <input
      type={typeAttr}
      placeholder={placeholder}
      className={definition.format === 'pan' || definition.format === 'gstin' ? 'uppercase' : undefined}
      {...common}
      {...field}
    />
  )
}

export default function PartyFormPage() {
  const { id } = useParams()
  const [searchParams] = useSearchParams()
  const isEdit = !!id
  const navigate = useNavigate()
  const partyQuery = useParty(id)
  const definitionsQuery = useCustomFields()
  const customTypes = useCustomTypes().data ?? []
  const save = useSaveParty(id)
  const [formError, setFormError] = useState<string | null>(null)

  const {
    register,
    handleSubmit,
    reset,
    setError,
    setFocus,
    clearErrors,
    control,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    // New parties can be pre-filled from the URL (e.g. from an invoice's extracted details).
    defaultValues: {
      ...toFormValues(),
      ...(id
        ? {}
        : {
            display_name: (searchParams.get('display_name') ?? '').slice(0, 255),
            gstin: (searchParams.get('gstin') ?? '').slice(0, 15),
            billing_address: (searchParams.get('billing_address') ?? '').slice(0, 1000),
          }),
    },
    mode: 'onBlur', // validate a field when the user leaves it…
    reValidateMode: 'onChange', // …then live as they correct it
    shouldFocusError: true,
  })
  const partyType = useWatch({ control, name: 'type' })
  const emailValue = useWatch({ control, name: 'email' })

  useEffect(() => {
    if (partyQuery.data) reset(toFormValues(partyQuery.data))
  }, [partyQuery.data, reset])

  // Focus the custom type input when "Other" is chosen; drop its error otherwise.
  useEffect(() => {
    if (partyType === 'other') setFocus('custom_type')
    else clearErrors('custom_type')
  }, [partyType, setFocus, clearErrors])

  const definitions = definitionsQuery.data ?? []

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    const { custom, ...standard } = values
    const input: PartyInput = {
      ...standard,
      custom_type: standard.type === 'other' ? (standard.custom_type ?? '').trim() : '',
      // Every defined field is sent; a blank value clears it.
      custom_values: definitions.map((d) => ({
        definition_id: d.id,
        value_text: (custom[d.id] ?? '').toString(),
      })),
    }
    try {
      const party = await save.mutateAsync(input)
      navigate(`/parties/${party.id}`)
    } catch (error) {
      applyServerErrors(error)
    }
  })

  function applyServerErrors(error: unknown) {
    if (!axios.isAxiosError<ApiErrorBody>(error)) {
      setFormError(errorMessage(error))
      return
    }
    const fields = error.response?.data?.error?.fields ?? {}
    let applied = false
    for (const [key, messages] of Object.entries(fields)) {
      const message = messages.join(' ')
      if (key.startsWith('custom_values.')) {
        const defId = key.split('.')[1]
        if (definitions.some((d) => d.id === defId)) {
          setError(`custom.${defId}`, { type: 'server', message }, { shouldFocus: !applied })
          applied = true
        }
      } else if ((STANDARD_FIELDS as readonly string[]).includes(key)) {
        setError(key as StandardField, { type: 'server', message }, { shouldFocus: !applied })
        applied = true
      }
    }
    if (!applied) setFormError(errorMessage(error))
  }

  if (isEdit && partyQuery.isPending) return <PageSkeleton variant="form" />
  if (isEdit && partyQuery.isError)
    return <p className="form-error">{errorMessage(partyQuery.error)}</p>

  const a11y = (name: StandardField) => ({
    'aria-invalid': !!errors[name],
    'aria-describedby': errors[name] ? `${name}-error` : undefined,
  })

  const textField = (
    name: StandardField,
    label: string,
    validate: Validator | Record<string, Validator>,
    props: InputHTMLAttributes<HTMLInputElement> = {},
    hint?: string,
  ) => (
    <label className="field">
      <span>{label}</span>
      <input
        {...props}
        {...a11y(name)}
        {...register(name, { validate } as RegisterOptions<FormValues, StandardField>)}
      />
      <ErrorText error={errors[name]} id={`${name}-error`} />
      {hint && !errors[name] && <small className="field-nudge">{hint}</small>}
    </label>
  )

  const errorCount =
    Object.keys(errors).filter((k) => k !== 'custom').length +
    Object.keys(errors.custom ?? {}).length

  return (
    <>
      <div className="page-header">
        <h1>{isEdit ? `Edit ${partyQuery.data?.display_name}` : 'Add party'}</h1>
      </div>

      <form className="form-card" onSubmit={onSubmit} noValidate>
        {formError && (
          <p className="form-error" role="alert">
            {formError}
          </p>
        )}
        {errorCount > 0 && !formError && (
          <p className="form-error" role="status">
            Please fix {errorCount === 1 ? 'the highlighted field' : `${errorCount} highlighted fields`}{' '}
            before saving.
          </p>
        )}

        <fieldset className="form-section">
          <legend>Details</legend>
          <div className="form-grid">
            <label className="field">
              <span>Party type *</span>
              <select {...a11y('type')} {...register('type', { required: 'Choose a party type.' })}>
                {(Object.keys(PARTY_TYPE_LABELS) as PartyType[]).map((t) => (
                  <option key={t} value={t}>
                    {PARTY_TYPE_LABELS[t]}
                  </option>
                ))}
              </select>
              <ErrorText error={errors.type} id="type-error" />
            </label>

            {partyType === 'other' && (
              <label className="field">
                <span>Custom party type *</span>
                <input
                  list="custom-type-suggestions"
                  placeholder="e.g. Transporter"
                  autoComplete="off"
                  aria-required
                  {...a11y('custom_type')}
                  {...register('custom_type', {
                    // Kept while hidden (so toggling back restores it) but only checked for "Other".
                    validate: (v, form) => {
                      if (form.type !== 'other') return true
                      if (!v || !v.trim()) return 'Enter a custom party type, e.g. Transporter.'
                      return maxLength(100)(v)
                    },
                  })}
                />
                <datalist id="custom-type-suggestions">
                  {customTypes.map((t) => (
                    <option key={t} value={t} />
                  ))}
                </datalist>
                <ErrorText error={errors.custom_type} id="custom_type-error" />
              </label>
            )}

            {textField(
              'display_name',
              'Display name *',
              (v) => (v.trim() !== '' ? maxLength(255)(v) : 'Enter a display name.'),
              { 'aria-required': true },
            )}
            {textField(
              'company_name',
              'Company name',
              maxLength(255),
              { autoComplete: 'organization' },
            )}
            {textField('contact_person', 'Contact person', maxLength(255))}
            {textField(
              'email',
              'Email',
              { format: validateEmail, length: maxLength(255) },
              { type: 'email', autoComplete: 'email', placeholder: 'accounts@example.com' },
              (emailValue ?? '').trim() ? undefined : 'Add an email to send invoices directly.',
            )}
            {textField(
              'phone',
              'Phone',
              validatePhone,
              { type: 'tel', autoComplete: 'tel', placeholder: '+91 98765 43210' },
            )}
            {textField(
              'gstin',
              'GSTIN',
              validateGstin,
              { maxLength: 15, placeholder: '27AAPFU0939F1ZV', className: 'uppercase' },
            )}
            {textField(
              'pan',
              'PAN',
              validatePan,
              { maxLength: 10, placeholder: 'AAPFU0939F', className: 'uppercase' },
            )}
            {textField(
              'bank_account_number',
              'Bank account number',
              validateBankAccount,
              { inputMode: 'numeric', placeholder: '9–18 digits', maxLength: 40 },
            )}
          </div>
          <label className="field">
            <span>Billing address</span>
            <textarea
              rows={3}
              {...a11y('billing_address')}
              {...register('billing_address', { validate: maxLength(1000) })}
            />
            <ErrorText error={errors.billing_address} id="billing_address-error" />
          </label>
          <label className="field">
            <span>Notes</span>
            <textarea rows={3} {...a11y('notes')} {...register('notes', { validate: maxLength(5000) })} />
            <ErrorText error={errors.notes} id="notes-error" />
          </label>
        </fieldset>

        <fieldset className="form-section">
          <legend>Custom fields</legend>
          {definitionsQuery.isPending ? (
            <p className="muted">Loading fields…</p>
          ) : definitions.length === 0 ? (
            <p className="muted">
              No custom fields defined. <Link to="/settings/custom-fields">Add some</Link>.
            </p>
          ) : (
            <div className="form-grid">
              {definitions.map((d) => (
                <label key={d.id} className="field">
                  <span>
                    {d.label}
                    {d.is_required && ' *'}
                  </span>
                  <CustomFieldInput definition={d} register={register} invalid={!!errors.custom?.[d.id]} />
                  <ErrorText error={errors.custom?.[d.id]} id={`custom.${d.id}-error`} />
                </label>
              ))}
            </div>
          )}
        </fieldset>

        <div className="form-actions">
          <Link to={isEdit ? `/parties/${id}` : '/parties'} className="btn-secondary">
            Cancel
          </Link>
          <button type="submit" className="btn-primary" disabled={isSubmitting}>
            {isSubmitting ? 'Saving…' : isEdit ? 'Save changes' : 'Create party'}
          </button>
        </div>
      </form>
    </>
  )
}
