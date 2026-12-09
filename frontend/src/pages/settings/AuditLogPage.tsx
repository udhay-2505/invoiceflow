import { Link, useSearchParams } from 'react-router-dom'
import { AUDIT_PAGE_SIZE } from '../../api/audit'
import { errorMessage } from '../../api/client'
import { useMe } from '../../hooks/useAuth'
import { useAuditLog } from '../../hooks/useAuditLog'
import type { AuditLogEntry } from '../../types/api'
import { SettingsTabs } from './SettingsTabs'

const ENTITY_TYPES: Record<string, string> = {
  invoice: 'Invoice',
  payment: 'Payment',
  party: 'Party',
  custom_field_definition: 'Custom field',
  workspace: 'Workspace',
  export: 'Export',
  user: 'User',
}

const ACTIONS = [
  'created',
  'updated',
  'confirmed',
  'archived',
  'unarchived',
  'deleted',
  'payment_added',
  'payment_updated',
  'payment_deleted',
  'overpayment_confirmed',
  'csv_export',
  'login',
]

const humanize = (value: string) => value.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())

function formatTimestamp(iso: string, timeZone: string | undefined): string {
  const options: Intl.DateTimeFormatOptions = {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  }
  try {
    return new Intl.DateTimeFormat('en-IN', { ...options, timeZone }).format(new Date(iso))
  } catch {
    return new Intl.DateTimeFormat('en-IN', options).format(new Date(iso))
  }
}

/** Where an entry's record lives in the app, or null when it has no page. */
function entityHref(entry: AuditLogEntry): string | null {
  if (entry.entity_type === 'invoice') return `/invoices/${entry.entity_id}`
  if (entry.entity_type === 'party') return `/parties/${entry.entity_id}`
  if (entry.entity_type === 'payment' && entry.invoice_id) return `/invoices/${entry.invoice_id}`
  return null
}

function EntityId({ entry }: { entry: AuditLogEntry }) {
  const short = <code>{entry.entity_id.slice(0, 8)}…</code>
  const href = entityHref(entry)
  if (!href) return <span title={entry.entity_id}>{short}</span>
  const label =
    entry.entity_type === 'payment' ? 'Open the invoice for this payment' : `Open this ${entry.entity_type}`
  return (
    <Link to={href} title={`${label} (${entry.entity_id})`}>
      {short}
    </Link>
  )
}

/** /audit-log — the workspace's audit trail, 50 entries per page, filterable. */
export default function AuditLogPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const entityType = searchParams.get('entity_type') ?? ''
  const action = searchParams.get('action') ?? ''
  const fromDate = searchParams.get('from_date') ?? ''
  const toDate = searchParams.get('to_date') ?? ''
  const page = Math.max(1, Number.parseInt(searchParams.get('page') ?? '1', 10) || 1)
  const timeZone = useMe().data?.workspace.timezone
  const { data, isPending, isError, error, isFetching } = useAuditLog({
    ...(entityType ? { entity_type: entityType } : {}),
    ...(action ? { action } : {}),
    ...(fromDate ? { from_date: fromDate } : {}),
    ...(toDate ? { to_date: toDate } : {}),
    page,
  })
  const entries = data?.results ?? []
  const totalPages = Math.max(1, Math.ceil((data?.count ?? 0) / AUDIT_PAGE_SIZE))

  const setFilter = (name: string, value: string) => {
    const next = new URLSearchParams(searchParams)
    if (value) next.set(name, value)
    else next.delete(name)
    next.delete('page') // a new filter starts again from page 1
    setSearchParams(next, { replace: true })
  }

  const goToPage = (target: number) => {
    const next = new URLSearchParams(searchParams)
    if (target > 1) next.set('page', String(target))
    else next.delete('page')
    setSearchParams(next)
    window.scrollTo({ top: 0 })
  }

  return (
    <>
      <SettingsTabs />
      <div className="page-header">
        <div>
          <h1>Audit log</h1>
          <p className="muted">
            Every recorded change in this workspace, newest first
            {data ? ` (${data.count.toLocaleString('en-IN')} entries)` : ''}.
          </p>
        </div>
      </div>

      <div className="audit-filters">
        <label className="field">
          <span>Entity type</span>
          <select value={entityType} onChange={(e) => setFilter('entity_type', e.target.value)}>
            <option value="">All types</option>
            {Object.entries(ENTITY_TYPES).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Action</span>
          <select value={action} onChange={(e) => setFilter('action', e.target.value)}>
            <option value="">All actions</option>
            {ACTIONS.map((value) => (
              <option key={value} value={value}>
                {humanize(value)}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>From</span>
          <input
            type="date"
            value={fromDate}
            max={toDate || undefined}
            onChange={(e) => setFilter('from_date', e.target.value)}
          />
        </label>
        <label className="field">
          <span>To</span>
          <input
            type="date"
            value={toDate}
            min={fromDate || undefined}
            onChange={(e) => setFilter('to_date', e.target.value)}
          />
        </label>
      </div>

      {isPending ? (
        <p className="muted">Loading…</p>
      ) : isError ? (
        <p className="form-error">
          {errorMessage(error)}{' '}
          {page > 1 && (
            <button type="button" className="btn-link" onClick={() => goToPage(1)}>
              Go to page 1
            </button>
          )}
        </p>
      ) : entries.length === 0 && page === 1 ? (
        <p className="empty-state">No audit entries match these filters.</p>
      ) : (
        <div className="table-wrap">
          <table className="table audit-table">
            <thead>
              <tr>
                <th scope="col">Time</th>
                <th scope="col">Actor</th>
                <th scope="col">Entity type</th>
                <th scope="col">Entity id</th>
                <th scope="col">Action</th>
                <th scope="col">Changes</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry) => (
                <tr key={entry.id}>
                  <td className="nowrap">{formatTimestamp(entry.created_at, timeZone)}</td>
                  <td>{entry.actor_name}</td>
                  <td>{ENTITY_TYPES[entry.entity_type] ?? humanize(entry.entity_type)}</td>
                  <td>
                    <EntityId entry={entry} />
                  </td>
                  <td>{humanize(entry.action)}</td>
                  <td>
                    {entry.changes && Object.keys(entry.changes).length > 0 ? (
                      <details className="audit-changes">
                        <summary>
                          {Object.keys(entry.changes).length} field
                          {Object.keys(entry.changes).length === 1 ? '' : 's'}
                        </summary>
                        <pre>{JSON.stringify(entry.changes, null, 2)}</pre>
                      </details>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {!isPending && !isError && (data?.count ?? 0) > 0 && (
        <div className="pagination" aria-busy={isFetching}>
          <span className="muted small">
            Page {page} of {totalPages}
          </span>
          <button
            type="button"
            className="btn-secondary"
            disabled={page <= 1 || isFetching}
            onClick={() => goToPage(page - 1)}
          >
            Previous
          </button>
          <button
            type="button"
            className="btn-secondary"
            disabled={!data?.next || isFetching}
            onClick={() => goToPage(page + 1)}
          >
            Next
          </button>
        </div>
      )}
    </>
  )
}
