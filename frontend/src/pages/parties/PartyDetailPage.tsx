import { Link, useNavigate, useParams } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { useCustomFields } from '../../hooks/useCustomFields'
import { useDeleteParty, useParty, useSetArchived } from '../../hooks/useParties'
import type { CustomFieldDefinition } from '../../types/api'
import { formatDate } from '../../utils/dates'
import { formatINRFromDecimal } from '../../utils/money'
import { partyTypeLabel } from './labels'

/** Display text for a stored custom value; '' when unset (Field shows a dash). */
function formatCustomValue(definition: CustomFieldDefinition, value: string): string {
  if (!value) return ''
  if (definition.format === 'amount') {
    try {
      return formatINRFromDecimal(value)
    } catch {
      return value
    }
  }
  if (definition.field_type === 'date') return formatDate(value)
  if (definition.field_type === 'number') {
    const n = Number(value)
    return Number.isFinite(n) ? n.toLocaleString('en-IN', { maximumFractionDigits: 20 }) : value
  }
  return value
}

function Field({ label, value }: { label: string; value: string }) {
  return (
    <div className="dl-row">
      <dt>{label}</dt>
      <dd className={value ? undefined : 'muted'}>{value || '—'}</dd>
    </div>
  )
}

export default function PartyDetailPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data: party, isPending, isError, error } = useParty(id)
  const definitions = useCustomFields().data ?? []
  const setArchived = useSetArchived(id!)
  const deleteParty = useDeleteParty()

  if (isPending) return <p className="muted">Loading…</p>
  if (isError) return <p className="form-error">{errorMessage(error)}</p>

  const valuesByDef = new Map(party.custom_values.map((v) => [v.definition_id, v]))

  const onDelete = async () => {
    const ok = window.confirm(
      `Permanently delete ${party.display_name}? This can't be undone. Archive instead to hide it but keep its history.`,
    )
    if (!ok) return
    await deleteParty.mutateAsync(party.id)
    navigate('/parties', { replace: true })
  }

  const busy = setArchived.isPending || deleteParty.isPending
  const actionError = setArchived.error ?? deleteParty.error

  return (
    <>
      <div className="page-header">
        <div>
          <Link to="/parties" className="muted small">
            ← All parties
          </Link>
          <h1>
            {party.display_name}{' '}
            {party.is_archived && <span className="badge badge-archived">Archived</span>}
          </h1>
          <span className={`badge badge-${party.type}`}>{partyTypeLabel(party)}</span>
          {party.type === 'other' && <span className="muted small"> · Other party type</span>}
        </div>
        <div className="actions">
          <Link to={`/parties/${party.id}/edit`} className="btn-primary">
            Edit
          </Link>
          <button
            type="button"
            className="btn-secondary"
            disabled={busy}
            onClick={() => setArchived.mutate(!party.is_archived)}
          >
            {party.is_archived ? 'Restore' : 'Archive'}
          </button>
          <button type="button" className="btn-danger" disabled={busy} onClick={onDelete}>
            Delete
          </button>
        </div>
      </div>

      {actionError && <p className="form-error">{errorMessage(actionError)}</p>}

      <div className="detail-grid">
        <section className="card">
          <h2>Details</h2>
          <dl className="dl">
            <Field label="Company name" value={party.company_name} />
            <Field label="Contact person" value={party.contact_person} />
            <Field label="Email" value={party.email} />
            <Field label="Phone" value={party.phone} />
            <Field label="GSTIN" value={party.gstin} />
            <Field label="Bank account" value={party.bank_account_number} />
            <Field label="Billing address" value={party.billing_address} />
            <Field label="Notes" value={party.notes} />
          </dl>
        </section>

        <section className="card">
          <h2>Custom fields</h2>
          {definitions.length === 0 ? (
            <p className="muted">No custom fields defined.</p>
          ) : (
            <dl className="dl">
              {definitions.map((d) => (
                <Field
                  key={d.id}
                  label={d.label}
                  value={formatCustomValue(d, valuesByDef.get(d.id)?.value_text ?? '')}
                />
              ))}
            </dl>
          )}
        </section>

        <section className="card">
          <h2>Related invoices</h2>
          <p className="muted">Invoices for this party will appear here once invoice upload is available.</p>
        </section>

        <section className="card">
          <h2>Payment history</h2>
          <p className="muted">Payments recorded against this party's invoices will appear here.</p>
        </section>
      </div>
    </>
  )
}
