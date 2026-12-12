import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { downloadEstimatePdf, type EstimateListParams } from '../../api/estimates'
import { errorMessage } from '../../api/client'
import { ActionsMenu, type MenuAction } from '../../components/shared/ActionsMenu'
import { Modal } from '../../components/shared/Modal'
import { Toast } from '../../components/shared/Toast'
import {
  useConvertEstimate,
  useDeleteEstimate,
  useEstimates,
  useMarkEstimateSent,
} from '../../hooks/useEstimates'
import type { EstimateListRow, EstimateStatus } from '../../types/api'
import { formatDate } from '../../utils/dates'
import { formatAmount } from '../invoices/format'
import { PartyFilter } from '../invoices/PartyFilter'
import { EstimateStatusBadge } from './components'
import { CAN, ESTIMATE_STATUS_LABELS, ESTIMATE_STATUSES } from './labels'
import { FileSignature, Search } from 'lucide-react'
import { EmptyState } from '../../components/ui/EmptyState'
import { SkeletonTable } from '../../components/ui/Skeleton'

const PAGE_SIZE = 20

/** /estimates — every estimate, newest first, with filters in the URL. */
export default function EstimateListPage() {
  const navigate = useNavigate()
  const [searchParams, setSearchParams] = useSearchParams()
  const status = (searchParams.get('status') ?? '') as EstimateStatus | ''
  const partyId = searchParams.get('party_id') ?? ''
  const dateFrom = searchParams.get('date_from') ?? ''
  const dateTo = searchParams.get('date_to') ?? ''
  const page = Math.max(1, Number(searchParams.get('page')) || 1)
  const [search, setSearch] = useState(searchParams.get('search') ?? '')
  const [toast, setToast] = useState<string | null>(null)
  const dismissToast = useCallback(() => setToast(null), [])
  const [deleting, setDeleting] = useState<EstimateListRow | null>(null)

  const setParam = (name: string, value: string) => {
    const next = new URLSearchParams(searchParams)
    if (value) next.set(name, value)
    else next.delete(name)
    if (name !== 'page') next.delete('page') // new filters start from page 1
    setSearchParams(next, { replace: true })
  }

  useEffect(() => {
    const handle = setTimeout(() => {
      if ((searchParams.get('search') ?? '') !== search.trim()) setParam('search', search.trim())
    }, 300)
    return () => clearTimeout(handle)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [search])

  const params: EstimateListParams = {
    ...(status ? { status } : {}),
    ...(partyId ? { party_id: partyId } : {}),
    ...(searchParams.get('search') ? { search: searchParams.get('search')! } : {}),
    ...(dateFrom ? { date_from: dateFrom } : {}),
    ...(dateTo ? { date_to: dateTo } : {}),
    page,
    page_size: PAGE_SIZE,
  }
  const { data, isPending, isError, error, isFetching } = useEstimates(params)
  const rows = data?.data ?? []
  const total = data?.meta.total ?? 0
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const filtered = !!(status || partyId || dateFrom || dateTo || searchParams.get('search'))

  const send = useMarkEstimateSent()
  const convert = useConvertEstimate()
  const remove = useDeleteEstimate()

  const run = async (work: () => Promise<unknown>, success?: string) => {
    try {
      await work()
      if (success) setToast(success)
    } catch (err) {
      setToast(errorMessage(err))
    }
  }

  const actionsFor = (row: EstimateListRow): MenuAction[] => {
    const actions: MenuAction[] = [
      { key: 'view', label: 'View', onSelect: () => navigate(`/estimates/${row.id}`) },
    ]
    if (CAN.edit(row.status))
      actions.push({ key: 'edit', label: 'Edit', onSelect: () => navigate(`/estimates/${row.id}/edit`) })
    actions.push({
      key: 'pdf',
      label: 'Download PDF',
      onSelect: () => run(() => downloadEstimatePdf(row.id, row.estimate_number)),
    })
    if (CAN.send(row.status))
      actions.push({
        key: 'send',
        label: 'Mark sent',
        onSelect: () => run(() => send.mutateAsync(row.id), `Estimate ${row.estimate_number} marked as sent.`),
      })
    if (CAN.convert(row.status))
      actions.push({
        key: 'convert',
        label: 'Convert to invoice',
        onSelect: () =>
          run(async () => {
            const invoice = await convert.mutateAsync(row.id)
            navigate(`/invoices/${invoice.invoice_id}`)
          }),
      })
    if (CAN.delete(row.status))
      actions.push({ key: 'delete', label: 'Delete', danger: true, onSelect: () => setDeleting(row) })
    return actions
  }

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Estimates</h1>
          <p className="muted">Quotes you send to customers; convert accepted ones into invoices.</p>
        </div>
        <Link to="/estimates/new" className="btn-primary">
          New estimate
        </Link>
      </div>

      <div className="toolbar estimate-filters">
        <label className="field">
          <span>Status</span>
          <select className="filter-select" value={status} onChange={(e) => setParam('status', e.target.value)}>
            <option value="">All statuses</option>
            {ESTIMATE_STATUSES.map((value) => (
              <option key={value} value={value}>
                {ESTIMATE_STATUS_LABELS[value]}
              </option>
            ))}
          </select>
        </label>
        <div className="field">
          <span>Party</span>
          <PartyFilter value={partyId} onChange={(id) => setParam('party_id', id)} />
        </div>
        <label className="field">
          <span>From</span>
          <input
            type="date"
            value={dateFrom}
            max={dateTo || undefined}
            onChange={(e) => setParam('date_from', e.target.value)}
          />
        </label>
        <label className="field">
          <span>To</span>
          <input
            type="date"
            value={dateTo}
            min={dateFrom || undefined}
            onChange={(e) => setParam('date_to', e.target.value)}
          />
        </label>
        <label className="field">
          <span>Search</span>
          <input
            type="search"
            className="search-input"
            placeholder="Estimate # or party…"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
        </label>
      </div>

      {isPending ? (
        <SkeletonTable rows={6} columns={7} label="Loading estimates" />
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : rows.length === 0 ? (
        <div className="ui-card">
          {filtered ? (
            <EmptyState icon={Search} title="No estimates match these filters" body="Try a different status, party, date or search." />
          ) : (
            <EmptyState
              icon={FileSignature}
              title="No estimates yet"
              body="Send quotes to customers and convert accepted ones into invoices."
              action={
                <Link to="/estimates/new" className="btn-primary">
                  New estimate
                </Link>
              }
            />
          )}
        </div>
      ) : (
        <div className={`table-wrap${isFetching ? ' is-refreshing' : ''}`}>
          <table className="table estimates-table">
            <thead>
              <tr>
                <th scope="col">Estimate #</th>
                <th scope="col">Party</th>
                <th scope="col">Date</th>
                <th scope="col">Valid until</th>
                <th scope="col" className="num">Amount</th>
                <th scope="col">Status</th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.id} className="clickable-row" onClick={() => navigate(`/estimates/${row.id}`)}>
                  <td>
                    <Link to={`/estimates/${row.id}`} onClick={(e) => e.stopPropagation()}>
                      {row.estimate_number}
                    </Link>
                  </td>
                  <td>{row.party?.display_name ?? <span className="muted">—</span>}</td>
                  <td>{formatDate(row.estimate_date)}</td>
                  <td>{formatDate(row.valid_until)}</td>
                  <td className="num">{formatAmount(row.total, row.currency)}</td>
                  <td>
                    <EstimateStatusBadge status={row.status} />
                  </td>
                  <td className="row-actions-cell">
                    <ActionsMenu label={`estimate ${row.estimate_number}`} actions={actionsFor(row)} />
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
          <button
            type="button"
            className="btn-secondary"
            disabled={page <= 1}
            onClick={() => setParam('page', String(page - 1))}
          >
            Previous
          </button>
          <button
            type="button"
            className="btn-secondary"
            disabled={page >= pages}
            onClick={() => setParam('page', String(page + 1))}
          >
            Next
          </button>
        </div>
      )}

      {deleting && (
        <Modal title="Delete Estimate?" onClose={() => setDeleting(null)} closeDisabled={remove.isPending}>
          <p>Delete estimate {deleting.estimate_number}? This cannot be undone.</p>
          {remove.error && <p className="form-error">{errorMessage(remove.error)}</p>}
          <div className="form-actions">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setDeleting(null)}
              disabled={remove.isPending}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn-delete"
              disabled={remove.isPending}
              onClick={async () => {
                try {
                  await remove.mutateAsync(deleting.id)
                  setDeleting(null)
                  setToast(`Estimate ${deleting.estimate_number} deleted.`)
                } catch {
                  /* shown in the dialog */
                }
              }}
            >
              Delete
            </button>
          </div>
        </Modal>
      )}

      {toast && <Toast message={toast} tone="info" onDismiss={dismissToast} />}
    </>
  )
}
