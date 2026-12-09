import axios from 'axios'
import { useEffect, useState } from 'react'
import { useForm, useWatch } from 'react-hook-form'
import type { CustomFieldInput } from '../../api/customFields'
import { errorMessage } from '../../api/client'
import {
  useCustomFields,
  useDeleteCustomField,
  useSaveCustomField,
} from '../../hooks/useCustomFields'
import type {
  ApiErrorBody,
  CustomFieldDefinition,
  CustomFieldFormat,
  CustomFieldType,
} from '../../types/api'
import { SettingsTabs } from './SettingsTabs'

const TYPE_LABELS: Record<CustomFieldType, string> = {
  text: 'Text',
  number: 'Number',
  date: 'Date',
  dropdown: 'Dropdown',
}

const FORMAT_LABELS: Record<Exclude<CustomFieldFormat, ''>, string> = {
  pan: 'PAN (ABCPE1234F)',
  gstin: 'GSTIN',
  email: 'Email address',
  phone: 'Phone number',
  amount: 'Amount (₹, ≥ 0, 2 decimals)',
  integer: 'Whole number',
}

/** Formats each field type supports; mirrors CustomFieldDefinition.FORMATS_BY_TYPE. */
const FORMATS_BY_TYPE: Record<CustomFieldType, Exclude<CustomFieldFormat, ''>[]> = {
  text: ['pan', 'gstin', 'email', 'phone'],
  number: ['amount', 'integer'],
  date: [],
  dropdown: [],
}

interface FormValues {
  label: string
  field_type: CustomFieldType
  format: CustomFieldFormat
  /** One option per line (dropdown only). */
  options: string
  is_required: boolean
  sort_order: string
}

const FORM_FIELDS = ['label', 'field_type', 'format', 'is_required', 'sort_order'] as const

function formatAllowed(type: CustomFieldType, format: CustomFieldFormat): boolean {
  return format === '' || (FORMATS_BY_TYPE[type] as CustomFieldFormat[]).includes(format)
}

function optionLines(text: string): string[] {
  return text
    .split('\n')
    .map((o) => o.trim())
    .filter(Boolean)
}

function validateOptions(text: string): true | string {
  const options = optionLines(text)
  if (options.length === 0) return 'Add at least one option.'
  if (options.some((o) => o.length > 100)) return 'Options must be 100 characters or fewer.'
  if (new Set(options).size !== options.length) return 'Options must be unique.'
  return true
}

function DefinitionForm({
  definition,
  nextSortOrder,
  onDone,
}: {
  definition?: CustomFieldDefinition
  nextSortOrder: number
  onDone: () => void
}) {
  const save = useSaveCustomField(definition?.id)
  const [formError, setFormError] = useState<string | null>(null)
  const {
    register,
    handleSubmit,
    control,
    setError,
    setValue,
    getValues,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>({
    defaultValues: {
      label: definition?.label ?? '',
      field_type: definition?.field_type ?? 'text',
      format: definition?.format ?? '',
      options: (definition?.dropdown_options ?? []).join('\n'),
      is_required: definition?.is_required ?? false,
      sort_order: String(definition?.sort_order ?? nextSortOrder),
    },
    mode: 'onBlur',
    reValidateMode: 'onChange',
  })
  const fieldType = useWatch({ control, name: 'field_type' })
  const formats = FORMATS_BY_TYPE[fieldType]

  // A format only makes sense for some types; drop it when the type no longer allows it.
  useEffect(() => {
    if (!formatAllowed(fieldType, getValues('format'))) setValue('format', '')
  }, [fieldType, getValues, setValue])

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    const input: CustomFieldInput = {
      label: values.label,
      field_type: values.field_type,
      format: formatAllowed(values.field_type, values.format) ? values.format : '',
      dropdown_options: values.field_type === 'dropdown' ? optionLines(values.options) : null,
      is_required: values.is_required,
      sort_order: Number(values.sort_order) || 0,
    }
    try {
      await save.mutateAsync(input)
      onDone()
    } catch (error) {
      const fields = axios.isAxiosError<ApiErrorBody>(error)
        ? (error.response?.data?.error?.fields ?? {})
        : {}
      let applied = false
      for (const [key, messages] of Object.entries(fields)) {
        const target = key === 'dropdown_options' ? 'options' : key
        if (target === 'options' || (FORM_FIELDS as readonly string[]).includes(target)) {
          setError(target as keyof FormValues, { type: 'server', message: messages.join(' ') })
          applied = true
        }
      }
      if (!applied) setFormError(errorMessage(error))
    }
  })

  return (
    <form className="form-card inline-form" onSubmit={onSubmit} noValidate>
      {formError && <p className="form-error">{formError}</p>}
      <div className="form-grid">
        <label className="field">
          <span>Label</span>
          <input
            aria-invalid={!!errors.label}
            maxLength={100}
            {...register('label', {
              validate: (v) => {
                if (v.trim() === '') return 'Enter a label.'
                return v.trim().length <= 100 || 'Keep the label under 100 characters.'
              },
            })}
          />
          {errors.label && <small className="field-error">{errors.label.message}</small>}
        </label>
        <label className="field">
          <span>Type</span>
          <select {...register('field_type')}>
            {(Object.keys(TYPE_LABELS) as CustomFieldType[]).map((t) => (
              <option key={t} value={t}>
                {TYPE_LABELS[t]}
              </option>
            ))}
          </select>
          {errors.field_type && (
            <small className="field-error">{errors.field_type.message}</small>
          )}
        </label>
        {formats.length > 0 && (
          <label className="field">
            <span>Format check</span>
            <select aria-invalid={!!errors.format} {...register('format')}>
              <option value="">None</option>
              {formats.map((f) => (
                <option key={f} value={f}>
                  {FORMAT_LABELS[f]}
                </option>
              ))}
            </select>
            {errors.format && <small className="field-error">{errors.format.message}</small>}
          </label>
        )}
        <label className="field">
          <span>Display order</span>
          <input
            type="text"
            inputMode="numeric"
            aria-invalid={!!errors.sort_order}
            {...register('sort_order', {
              validate: (v) => {
                if (!/^\d+$/.test(String(v).trim())) return 'Enter a whole number, 0 or more.'
                return Number(v) <= 10000 || 'Use a number up to 10000.'
              },
            })}
          />
          {errors.sort_order && (
            <small className="field-error">{errors.sort_order.message}</small>
          )}
        </label>
        <label className="field checkbox-field">
          <input type="checkbox" {...register('is_required')} />
          <span>Required on every party</span>
        </label>
      </div>
      {fieldType === 'dropdown' && (
        <label className="field">
          <span>Options (one per line)</span>
          <textarea
            rows={4}
            aria-invalid={!!errors.options}
            {...register('options', {
              validate: (v, form) => form.field_type !== 'dropdown' || validateOptions(v),
            })}
          />
          {errors.options && <small className="field-error">{errors.options.message}</small>}
        </label>
      )}
      <div className="form-actions">
        <button type="button" className="btn-secondary" onClick={onDone}>
          Cancel
        </button>
        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {isSubmitting ? 'Saving…' : definition ? 'Save field' : 'Add field'}
        </button>
      </div>
    </form>
  )
}

export default function CustomFieldsPage() {
  const { data: definitions, isPending, isError, error } = useCustomFields()
  const deleteField = useDeleteCustomField()
  /** null = no form open, 'new' = add form, otherwise the id being edited. */
  const [editing, setEditing] = useState<string | null>(null)

  const onDelete = (d: CustomFieldDefinition) => {
    const ok = window.confirm(
      `Delete "${d.label}"? Its value will be removed from every party. This can't be undone.`,
    )
    if (ok) deleteField.mutate(d.id)
  }

  if (isPending) return <p className="muted">Loading…</p>
  if (isError) return <p className="form-error">{errorMessage(error)}</p>

  const nextSortOrder = definitions.reduce((max, d) => Math.max(max, d.sort_order + 1), 0)

  return (
    <>
      <SettingsTabs />
      <div className="page-header">
        <div>
          <h1>Custom party fields</h1>
          <p className="muted">Extra fields shown on every customer and supplier.</p>
        </div>
        {editing === null && (
          <button type="button" className="btn-primary" onClick={() => setEditing('new')}>
            Add field
          </button>
        )}
      </div>

      {deleteField.error && <p className="form-error">{errorMessage(deleteField.error)}</p>}

      {editing === 'new' && (
        <DefinitionForm nextSortOrder={nextSortOrder} onDone={() => setEditing(null)} />
      )}

      {definitions.length === 0 ? (
        <p className="empty-state">No custom fields yet.</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Label</th>
                <th>Type</th>
                <th className="hide-sm">Options / format</th>
                <th>Required</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {definitions.map((d) =>
                editing === d.id ? (
                  <tr key={d.id}>
                    <td colSpan={5}>
                      <DefinitionForm
                        definition={d}
                        nextSortOrder={nextSortOrder}
                        onDone={() => setEditing(null)}
                      />
                    </td>
                  </tr>
                ) : (
                  <tr key={d.id}>
                    <td>{d.label}</td>
                    <td>{TYPE_LABELS[d.field_type]}</td>
                    <td className="hide-sm muted small">
                      {d.dropdown_options?.join(', ') ??
                        (d.format ? FORMAT_LABELS[d.format] : '—')}
                    </td>
                    <td>{d.is_required ? 'Yes' : 'No'}</td>
                    <td className="row-actions">
                      <button
                        type="button"
                        className="btn-link"
                        disabled={editing !== null}
                        onClick={() => setEditing(d.id)}
                      >
                        Edit
                      </button>
                      <button
                        type="button"
                        className="btn-link danger"
                        disabled={deleteField.isPending}
                        onClick={() => onDelete(d)}
                      >
                        Delete
                      </button>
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
