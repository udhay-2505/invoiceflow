import axios from 'axios'
import { useState } from 'react'
import { errorMessage } from '../../../api/client'
import { Card, CardHeader } from '../../../components/ui/Card'
import { Modal } from '../../../components/ui/Modal'
import { useShippingDetails } from '../../../hooks/useInvoices'
import type { ApiErrorBody, Invoice, ShippingDetails } from '../../../types/api'
import { formatINR } from '../../../utils/money'
import { ShippingFields } from './ShippingFields'
import {
  shippingErrors,
  shippingErrorsFromApi,
  shippingFromDetails,
  shippingPayload,
  type ShippingFormValues,
} from './shippingForm'

const joinParts = (...parts: string[]) => parts.filter(Boolean).join(' · ')

function summary(details: ShippingDetails): [string, string][] {
  const roundoffPaise = Math.round(Number(details.roundoff_amount) * 100)
  const rows: [string, string][] = [
    ['Financial year', details.financial_year],
    ['Invoice number prefix', details.invoice_number_prefix],
    ['State', joinParts(details.state, details.state_code && `Code ${details.state_code}`)],
    [
      'Consignee',
      [details.consignee_name, details.consignee_address, details.consignee_gstin && `GSTIN ${details.consignee_gstin}`]
        .filter(Boolean)
        .join('\n'),
    ],
    ['Port', details.port],
    ['Vessel / flight', details.vessel_flight],
    ['Weight', details.weight],
    ['Containers', details.containers_count],
    ['Cargo', details.cargo_description],
    ['B/E · B/L · Doc no.', joinParts(details.be_number, details.bl_number, details.doc_number)],
    ['Transportation', details.transport_from || details.transport_to ? `${details.transport_from || '?'} → ${details.transport_to || '?'}` : ''],
    ['Container numbers', details.container_numbers.join(', ')],
    [
      'Bank',
      [details.bank_account_name, joinParts(details.bank_account_number, details.bank_ifsc), details.bank_account_type]
        .filter(Boolean)
        .join('\n'),
    ],
    ['Signatory', joinParts(details.signatory_name, details.signatory_designation)],
    ['Jurisdiction', details.jurisdiction],
    ['Round off', roundoffPaise ? `${roundoffPaise > 0 ? '+' : '−'} ${formatINR(Math.abs(roundoffPaise))}` : ''],
  ]
  return rows.filter(([, value]) => value)
}

/** Shipping details of a shipping invoice, with edit and remove. */
export function ShippingSection({ invoice, readOnly }: { invoice: Invoice; readOnly: boolean }) {
  const details = invoice.shipping_details
  const { save, remove } = useShippingDetails(invoice.id)
  const [editing, setEditing] = useState<ShippingFormValues | null>(null)
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [removing, setRemoving] = useState(false)

  if (!details) return null

  const onSave = async () => {
    if (!editing) return
    setFormError(null)
    const checked = shippingErrors(editing)
    setErrors(checked)
    if (Object.keys(checked).length) return
    try {
      await save.mutateAsync(shippingPayload(editing))
      setEditing(null)
    } catch (error) {
      const fields = axios.isAxiosError<ApiErrorBody>(error) ? (error.response?.data?.error?.fields ?? {}) : {}
      const mapped = shippingErrorsFromApi(fields)
      setErrors(mapped)
      if (!Object.keys(mapped).length) setFormError(errorMessage(error))
    }
  }

  const onRemove = async () => {
    setFormError(null)
    try {
      await remove.mutateAsync()
      setRemoving(false)
    } catch (error) {
      setFormError(errorMessage(error))
    }
  }

  const rows = summary(details)
  return (
    <Card aria-labelledby="shipping-title">
      <CardHeader
        titleId="shipping-title"
        title="Shipping details"
        subtitle="Printed on the shipping invoice PDF."
        actions={
          readOnly ? undefined : (
            <>
              <button
                type="button"
                className="btn-link small"
                onClick={() => {
                  setErrors({})
                  setFormError(null)
                  setEditing(shippingFromDetails(details))
                }}
              >
                Edit
              </button>
              <button type="button" className="btn-link small danger" onClick={() => setRemoving(true)}>
                Remove
              </button>
            </>
          )
        }
      />
      <div className="ui-card-body">
        {rows.length ? (
          <dl className="shipping-summary">
            {rows.map(([label, value]) => (
              <div key={label}>
                <dt>{label}</dt>
                <dd>{value}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="muted">No shipping details entered yet.</p>
        )}
      </div>

      {editing && (
        <Modal title="Edit shipping details" onClose={() => setEditing(null)} closeDisabled={save.isPending} wide>
          {formError && (
            <p className="form-error" role="alert">
              {formError}
            </p>
          )}
          <ShippingFields values={editing} onChange={setEditing} errors={errors} />
          <div className="form-actions">
            <button type="button" className="btn-secondary" onClick={() => setEditing(null)} disabled={save.isPending}>
              Cancel
            </button>
            <button type="button" className="btn-primary" onClick={onSave} disabled={save.isPending}>
              {save.isPending ? 'Saving…' : 'Save'}
            </button>
          </div>
        </Modal>
      )}

      {removing && (
        <Modal title="Make this a standard invoice?" onClose={() => setRemoving(false)} closeDisabled={remove.isPending}>
          <p>
            The shipping details are deleted, the PDF goes back to the standard layout, and the total is no longer
            rounded to the rupee.
          </p>
          {formError && (
            <p className="form-error" role="alert">
              {formError}
            </p>
          )}
          <div className="form-actions">
            <button type="button" className="btn-secondary" onClick={() => setRemoving(false)} disabled={remove.isPending}>
              Cancel
            </button>
            <button type="button" className="btn-danger" onClick={onRemove} disabled={remove.isPending}>
              {remove.isPending ? 'Removing…' : 'Remove shipping details'}
            </button>
          </div>
        </Modal>
      )}
    </Card>
  )
}
