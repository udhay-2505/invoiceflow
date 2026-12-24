import { useState } from 'react'
import {
  MAX_LENGTH,
  normaliseContainer,
  type ShippingFormValues,
  type ShippingTextField,
} from './shippingForm'

interface Props {
  values: ShippingFormValues
  onChange: (values: ShippingFormValues) => void
  errors: Record<string, string>
}

interface FieldSpec {
  name: ShippingTextField
  label: string
  placeholder?: string
  multiline?: boolean
  wide?: boolean
  upper?: boolean
  hint?: string
}

const SECTIONS: { title: string; note?: string; fields: FieldSpec[] }[] = [
  {
    title: 'Invoice details',
    note: 'The financial year comes from the invoice date; state and code come from your workspace GSTIN when it is set.',
    fields: [
      { name: 'invoice_number_prefix', label: 'Invoice number prefix', placeholder: 'IMP/26-27/' },
      { name: 'state', label: 'State', placeholder: 'From your GSTIN' },
      { name: 'state_code', label: 'State code', placeholder: 'e.g. 24' },
    ],
  },
  {
    title: 'Consignee (shipped to)',
    note: 'Leave blank if it is the same as the billed party.',
    fields: [
      { name: 'consignee_name', label: 'Name' },
      { name: 'consignee_gstin', label: 'GSTIN', placeholder: '15 characters', upper: true },
      { name: 'consignee_address', label: 'Address', multiline: true, wide: true },
      { name: 'consignee_state', label: 'State', placeholder: 'From the GSTIN' },
      { name: 'consignee_state_code', label: 'State code', placeholder: 'From the GSTIN' },
    ],
  },
  {
    title: 'Shipment details',
    fields: [
      { name: 'port', label: 'Port' },
      { name: 'vessel_flight', label: 'Vessel / flight' },
      { name: 'weight', label: 'Weight', placeholder: 'e.g. 154.752 MTS' },
      { name: 'containers_count', label: 'No. of containers', placeholder: 'e.g. 6 CONT' },
      { name: 'cargo_description', label: 'Cargo', wide: true },
      { name: 'be_number', label: 'B/E number' },
      { name: 'bl_number', label: 'B/L number' },
      { name: 'doc_number', label: 'Document number' },
    ],
  },
  {
    title: 'Transportation',
    fields: [
      { name: 'transport_from', label: 'From' },
      { name: 'transport_to', label: 'To' },
    ],
  },
  {
    title: 'Bank details',
    note: 'Filled in from Settings › Company profile. Changes here apply to this invoice only.',
    fields: [
      { name: 'bank_account_name', label: 'Account name' },
      { name: 'bank_account_number', label: 'Account number' },
      { name: 'bank_account_type', label: 'Account type', placeholder: 'e.g. Current' },
      { name: 'bank_ifsc', label: 'IFSC', placeholder: 'HDFC0001234', upper: true },
      { name: 'bank_address', label: 'Bank address', multiline: true, wide: true },
    ],
  },
  {
    title: 'Signatory and jurisdiction',
    fields: [
      { name: 'signatory_name', label: 'Signatory name' },
      { name: 'signatory_designation', label: 'Designation', placeholder: 'Authorised Signatory' },
      {
        name: 'jurisdiction',
        label: 'Jurisdiction',
        placeholder: 'Subject to Gandhidham jurisdiction',
        wide: true,
      },
    ],
  },
]

/** The shipping-only sections of the invoice form, controlled by the parent. */
export function ShippingFields({ values, onChange, errors }: Props) {
  const set = (name: ShippingTextField, value: string) => onChange({ ...values, [name]: value })

  const renderField = (spec: FieldSpec) => {
    const id = `shipping-${spec.name}`
    const error = errors[spec.name]
    const common = {
      id,
      value: values[spec.name],
      placeholder: spec.placeholder,
      maxLength: MAX_LENGTH[spec.name],
      'aria-invalid': !!error,
    }
    return (
      <label key={spec.name} className={`field${spec.wide ? ' shipping-wide' : ''}`} htmlFor={id}>
        <span>{spec.label}</span>
        {spec.multiline ? (
          <textarea rows={2} {...common} onChange={(e) => set(spec.name, e.target.value)} />
        ) : (
          <input
            {...common}
            className={spec.upper ? 'upper-input' : undefined}
            onChange={(e) => set(spec.name, spec.upper ? e.target.value.toUpperCase() : e.target.value)}
          />
        )}
        {error && <small className="field-error">{error}</small>}
      </label>
    )
  }

  const containersAt = 3 // after transportation
  return (
    <div className="shipping-fields">
      {SECTIONS.map((section, index) => (
        <div key={section.title}>
          <fieldset className="shipping-section">
            <legend>{section.title}</legend>
            {section.note && <p className="muted shipping-note">{section.note}</p>}
            <div className="shipping-grid">{section.fields.map(renderField)}</div>
          </fieldset>
          {index === containersAt && (
            <ContainerList
              numbers={values.container_numbers}
              onChange={(container_numbers) => onChange({ ...values, container_numbers })}
              error={errors.container_numbers}
            />
          )}
        </div>
      ))}
    </div>
  )
}

function ContainerList({
  numbers,
  onChange,
  error,
}: {
  numbers: string[]
  onChange: (numbers: string[]) => void
  error?: string
}) {
  const [draft, setDraft] = useState('')

  const add = () => {
    // Paste-friendly: "EGHU8299816, MSCU1234567" or one per line adds several.
    const added = draft.split(/[\s,;]+/).map(normaliseContainer).filter(Boolean)
    if (!added.length) return
    onChange([...numbers, ...added.filter((n) => !numbers.includes(n))])
    setDraft('')
  }

  return (
    <fieldset className="shipping-section">
      <legend>Container numbers{numbers.length ? ` (${numbers.length})` : ''}</legend>
      <div className="field container-add">
        <input
          aria-label="Container number"
          placeholder="e.g. EGHU8299816; paste several separated by commas"
          className="upper-input"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') {
              e.preventDefault()
              add()
            }
          }}
        />
        <button type="button" className="btn-secondary" onClick={add} disabled={!draft.trim()}>
          Add
        </button>
      </div>
      {error && <small className="field-error">{error}</small>}
      {numbers.length > 0 && (
        <ol className="container-list">
          {numbers.map((number, index) => (
            <li key={`${number}-${index}`}>
              <span>{number}</span>
              <button
                type="button"
                aria-label={`Remove ${number}`}
                onClick={() => onChange(numbers.filter((_, i) => i !== index))}
              >
                ×
              </button>
            </li>
          ))}
        </ol>
      )}
    </fieldset>
  )
}
