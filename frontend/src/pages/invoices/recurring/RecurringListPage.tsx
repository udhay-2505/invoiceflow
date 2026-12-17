import { useCallback, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Plus, Repeat, Search } from 'lucide-react'
import { errorMessage } from '../../../api/client'
import { Topbar } from '../../../components/layout/Topbar'
import { ActionsMenu, type MenuAction } from '../../../components/shared/ActionsMenu'
import { Modal } from '../../../components/shared/Modal'
import { Toast } from '../../../components/shared/Toast'
import { Badge, ButtonLink, DirectionTag } from '../../../components/ui'
import { EmptyState } from '../../../components/ui/EmptyState'
import { SkeletonTable } from '../../../components/ui/Skeleton'
import {
  useDeleteRecurringInvoice,
  usePendingGeneratedInvoices,
  useRecurringInvoices,
  useSetRecurringActive,
} from '../../../hooks/useRecurring'
import type { RecurringInvoiceListRow, RecurringStatus } from '../../../types/api'
import '../../../styles/pages/invoices.css'
import { formatDate } from '../../../utils/dates'
import { formatAmount } from '../format'
import { InvoiceSectionTabs } from '../InvoiceSectionTabs'
import {
  FREQUENCY_LABELS,
  RECURRING_STATUS_LABELS,
  RECURRING_STATUS_TONES,
} from './labels'

const PAGE_SIZE = 20
const STATUS_CHIPS: { key: RecurringStatus | ''; label: string }[] = [
  { key: '', label: 'All' },
  { key: 'active', label: 'Active' },
  { key: 'paused', label: 'Paused' },
  { key: 'ended', label: 'Ended' },
]

/** Generated invoices waiting for someone to check and confirm them. */
function NeedsReview() {
  const { data } = usePendingGeneratedInvoices()
  if (!data?.length) return null
  return (
    <section className="ui-card recurring-review" aria-labelledby="recurring-review-heading">
      <div className="section-header">
        <h2 id="recurring-review-heading">Needs review</h2>
        <span className="muted small">
          {data.length} generated invoice{data.length === 1 ? '' : 's'} to check and confirm
        </span>
      </div>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Invoice #</th>
              <th scope="col">Party</th>
              <th scope="col">Date</th>
              <th scope="col" className="num">Amount</th>
              <th scope="col">
                <span className="sr-only">Review</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {data.map((invoice) => (
              <tr key={invoice.id}>
                <td>{invoice.invoice_number ?? <span className="muted">—</span>}</td>
                <td>{invoice.party?.display_name ?? <span className="muted">—</span>}</td>
                <td>{formatDate(invoice.invoice_date)}</td>
                <td className="num">{invoice.total ? formatAmount(invoice.total, invoice.currency) : '—'}</td>
                <td className="num">
                  <Link to={`/invoices/${invoice.id}/review`} className="btn-secondary btn-small">
                    Review
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

/** /invoices/recurring — schedules that generate an invoice every week/month/quarter/year. */
export default function RecurringListPage() {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const status = (searchParams.get('status') ?? '') as RecurringStatus | ''
  const page = Math.max(1, Number(searchParams.get('page')) || 1)
  const [toast, setToast] = useState<string | null>(null)
  const dismissToast = useCallback(() => setToast(null), [])
  const [deleting, setDeleting] = useState<RecurringInvoiceListRow | null>(null)

  const setParam = (name: string, value: string) => {
    const next = new URLSearchParams(searchParams)
    if (value) next.set(name, value)
    else next.delete(name)
    if (name !== 'page') next.delete('page')
    setSearchParams(next, { replace: true })
  }

  const { data, isPending, isError, error, isFetching } = useRecurringInvoices({
    ...(status ? { status } : {}),
    page,
    page_size: PAGE_SIZE,
  })
  const rows = data?.data ?? []
  const total = data?.meta.total ?? 0
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const setActive = useSetRecurringActive()
  const remove = useDeleteRecurringInvoice()

  const toggle = async (row: RecurringInvoiceListRow) => {
    const active = !row.is_active
    try {
      await setActive.mutateAsync({ id: row.id, active })
      setToast(
        active
          ? `Resumed: the next invoice for ${row.party.display_name} will be generated on schedule.`
          : `Paused: no invoices will be generated for ${row.party.display_name} until you resume.`,
      )
    } catch (err) {
      setToast(errorMessage(err))
    }
  }

  const actionsFor = (row: RecurringInvoiceListRow): MenuAction[] => [
    { key: 'edit', label: 'Edit', onSelect: () => navigate(`/invoices/recurring/${row.id}/edit`) },
    { key: 'toggle', label: row.is_active ? 'Pause' : 'Resume', onSelect: () => void toggle(row) },
    { key: 'delete', label: 'Delete', danger: true, onSelect: () => setDeleting(row) },
  ]

  const newButton = (
    <ButtonLink to="/invoices/recurring/new" variant="primary" icon={<Plus size={14} aria-hidden="true" />}>
      New recurring invoice
    </ButtonLink>
  )

  return (
    <>
      <Topbar
        title="Recurring invoices"
        subtitle={data ? `${total} schedule${total === 1 ? '' : 's'}${status ? ` ${RECURRING_STATUS_LABELS[status].toLowerCase()}` : ''}` : undefined}
        actions={newButton}
      />
      <InvoiceSectionTabs />

      <NeedsReview />

      <div className="list-toolbar">
        <div className="filter-pills" role="group" aria-label="Filter by status">
          {STATUS_CHIPS.map((chip) => (
            <button
              key={chip.key || 'all'}
              type="button"
              className="filter-pill"
              aria-pressed={status === chip.key}
              onClick={() => setParam('status', chip.key)}
            >
              {chip.label}
            </button>
          ))}
        </div>
      </div>

      {isPending ? (
        <SkeletonTable rows={5} columns={7} label="Loading recurring invoices" />
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : rows.length === 0 ? (
        <div className="ui-card">
          {status ? (
            <EmptyState icon={Search} title={`No ${RECURRING_STATUS_LABELS[status].toLowerCase()} schedules`} body="Try another status." />
          ) : (
            <EmptyState
              icon={Repeat}
              title="No recurring invoices yet"
              body="Set up an invoice once and InvoiceBook generates it every week, month, quarter or year for you to review."
              action={newButton}
            />
          )}
        </div>
      ) : (
        <div className={`table-wrap${isFetching ? ' is-refreshing' : ''}`}>
          <table className="table recurring-table">
            <thead>
              <tr>
                <th scope="col">Party</th>
                <th scope="col">Type</th>
                <th scope="col">Frequency</th>
                <th scope="col">Next invoice</th>
                <th scope="col" className="num">Amount</th>
                <th scope="col">Status</th>
                <th scope="col">Active</th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr
                  key={row.id}
                  className="clickable-row"
                  onClick={() => navigate(`/invoices/recurring/${row.id}/edit`)}
                >
                  <td>
                    <Link to={`/invoices/recurring/${row.id}/edit`} onClick={(e) => e.stopPropagation()}>
                      {row.party.display_name}
                    </Link>
                    {row.description && <div className="muted small recurring-description">{row.description}</div>}
                  </td>
                  <td>
                    <DirectionTag direction={row.direction} />
                  </td>
                  <td>{FREQUENCY_LABELS[row.frequency]}</td>
                  <td>
                    {row.status !== 'active' ? (
                      <span className="muted">—</span>
                    ) : (
                      formatDate(row.next_date)
                    )}
                    {row.end_date && <div className="muted small">until {formatDate(row.end_date)}</div>}
                  </td>
                  <td className="num">{formatAmount(row.total, row.currency)}</td>
                  <td>
                    <Badge tone={RECURRING_STATUS_TONES[row.status]}>{RECURRING_STATUS_LABELS[row.status]}</Badge>
                  </td>
                  <td onClick={(e) => e.stopPropagation()}>
                    <label className="switch-row recurring-switch">
                      <input
                        type="checkbox"
                        role="switch"
                        checked={row.is_active}
                        disabled={setActive.isPending}
                        onChange={() => void toggle(row)}
                        aria-label={`${row.is_active ? 'Pause' : 'Resume'} recurring invoice for ${row.party.display_name}`}
                      />
                    </label>
                  </td>
                  <td className="row-actions-cell" onClick={(e) => e.stopPropagation()}>
                    <ActionsMenu label={`recurring invoice for ${row.party.display_name}`} actions={actionsFor(row)} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {total > PAGE_SIZE && (
        <div className="pagination">
          <span className="muted small">
            Page {page} of {pages}
          </span>
          <button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => setParam('page', String(page - 1))}>
            Previous
          </button>
          <button type="button" className="btn-secondary" disabled={page >= pages} onClick={() => setParam('page', String(page + 1))}>
            Next
          </button>
        </div>
      )}

      {deleting && (
        <Modal title="Delete recurring invoice?" onClose={() => setDeleting(null)} closeDisabled={remove.isPending}>
          <p>
            Stop generating invoices for <strong>{deleting.party.display_name}</strong> and delete this schedule?
            Invoices it has already generated are kept. This cannot be undone.
          </p>
          {remove.error && <p className="form-error">{errorMessage(remove.error)}</p>}
          <div className="form-actions">
            <button type="button" className="btn-secondary" onClick={() => setDeleting(null)} disabled={remove.isPending}>
              Cancel
            </button>
            <button
              type="button"
              className="btn-delete"
              disabled={remove.isPending}
              onClick={async () => {
                try {
                  await remove.mutateAsync(deleting.id)
                  setToast(`Recurring invoice for ${deleting.party.display_name} deleted.`)
                  setDeleting(null)
                } catch {
                  /* shown in the dialog */
                }
              }}
            >
              {remove.isPending ? 'Deleting…' : 'Delete'}
            </button>
          </div>
        </Modal>
      )}

      {toast && <Toast message={toast} tone="info" onDismiss={dismissToast} />}
    </>
  )
}
