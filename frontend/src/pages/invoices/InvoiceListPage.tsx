import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { exportInvoicesCsv } from '../../api/exports'
import type { InvoiceListParams } from '../../api/invoices'
import { errorMessage } from '../../api/client'
import { Toast } from '../../components/shared/Toast'
import { useMe } from '../../hooks/useAuth'
import { useInvoices, useSetInvoiceArchived } from '../../hooks/useInvoices'
import type { Invoice, InvoiceDirection } from '../../types/api'
import { formatDate } from '../../utils/dates'
import { DirectionBadge, DisplayStatusBadge, PaymentProgress } from './components'
import { formatAmount, timingHint, todayInTimezone } from './format'
import { InvoiceActionDialogs, type InvoiceDialog } from './InvoiceActionDialogs'
import { PartyFilter } from './PartyFilter'
import { RowActionsMenu, type RowAction } from './RowActionsMenu'
import {
  loadSort,
  parseSort,
  saveSort,
  toSortParam,
  type SortColumn,
  type SortPreference,
} from './sortPreference'
import { UploadPanel } from './UploadPanel'

const PAGE_SIZE = 20

const DIRECTION_TABS: { value: '' | InvoiceDirection; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'incoming', label: 'Incoming' },
  { value: 'outgoing', label: 'Outgoing' },
]

/** Status chips: one active at a time; each maps to one API filter. */
const STATUS_CHIPS: { key: string; label: string; filter: Partial<InvoiceListParams> }[] = [
  { key: '', label: 'All', filter: {} },
  { key: 'unpaid', label: 'Unpaid', filter: { payment_status: 'unpaid' } },
  { key: 'partially_paid', label: 'Partially Paid', filter: { payment_status: 'partially_paid' } },
  { key: 'paid', label: 'Paid', filter: { payment_status: 'paid' } },
  { key: 'overdue', label: 'Overdue', filter: { timing_status: 'overdue' } },
  { key: 'due_soon', label: 'Due Soon', filter: { timing_status: 'due_soon' } },
]

const SORT_OPTIONS = [
  { value: '-invoice_date', label: 'Newest invoice date' },
  { value: 'invoice_date', label: 'Oldest invoice date' },
  { value: 'due_date', label: 'Due date (soonest)' },
  { value: '-due_date', label: 'Due date (latest)' },
  { value: '-total_paise', label: 'Total (highest)' },
  { value: 'total_paise', label: 'Total (lowest)' },
  { value: 'invoice_number', label: 'Invoice number (A–Z)' },
  { value: '-invoice_number', label: 'Invoice number (Z–A)' },
  { value: 'party__display_name', label: 'Party (A–Z)' },
  { value: '-party__display_name', label: 'Party (Z–A)' },
]

/** First click on a column sorts in its most useful direction; clicking again flips it. */
const FIRST_DIRECTION: Record<SortColumn, 'asc' | 'desc'> = {
  invoice_date: 'desc',
  due_date: 'asc',
  total_paise: 'desc',
  invoice_number: 'asc',
  party__display_name: 'asc',
}

export default function InvoiceListPage() {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const direction = (params.get('direction') ?? '') as '' | InvoiceDirection
  const archived = params.get('archived') === 'true'
  const search = params.get('search') ?? ''
  const statusKey = params.get('status') ?? ''
  const status = STATUS_CHIPS.find((c) => c.key === statusKey) ?? STATUS_CHIPS[0]
  const dateFrom = params.get('date_from') ?? ''
  const dateTo = params.get('date_to') ?? ''
  const partyId = params.get('party_id') ?? ''
  const [exporting, setExporting] = useState(false)
  const [toast, setToast] = useState<string | null>(null)
  const dismissToast = useCallback(() => setToast(null), [])
  const page = Math.max(1, Number(params.get('page')) || 1)
  const [showUpload, setShowUpload] = useState(false)
  const workspaceTimezone = useMe().data?.workspace.timezone
  const today = todayInTimezone(workspaceTimezone)

  // Row menus: exactly one can be open, identified by invoice id.
  const [openMenuId, setOpenMenuId] = useState<string | null>(null)
  const [dialog, setDialog] = useState<InvoiceDialog>(null)
  const restore = useSetInvoiceArchived()

  // Close the open menu on outside mousedown, Escape, scroll (anywhere) or resize.
  useEffect(() => {
    if (openMenuId === null) return
    const close = () => setOpenMenuId(null)
    const onMouseDown = (event: MouseEvent) => {
      const target = event.target as Element | null
      // Clicks inside the menu, or on a ⋯ button (which toggles itself), are handled there.
      if (target?.closest('[data-row-menu], [data-row-menu-trigger]')) return
      close()
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return
      document
        .querySelector<HTMLButtonElement>(`[data-row-menu-trigger="${openMenuId}"]`)
        ?.focus()
      close()
    }
    document.addEventListener('mousedown', onMouseDown)
    document.addEventListener('keydown', onKeyDown)
    window.addEventListener('scroll', close, true) // capture: also the table's own scroll
    window.addEventListener('resize', close)
    return () => {
      document.removeEventListener('mousedown', onMouseDown)
      document.removeEventListener('keydown', onKeyDown)
      window.removeEventListener('scroll', close, true)
      window.removeEventListener('resize', close)
    }
  }, [openMenuId])

  const onRowAction = (invoice: Invoice, action: RowAction) => {
    setOpenMenuId(null)
    if (action === 'view') navigate(`/invoices/${invoice.id}`)
    else if (action === 'restore') restore.mutate({ id: invoice.id, archived: false })
    else setDialog({ kind: action, invoice })
  }

  // Sort: an explicit ?sort= in the URL wins, otherwise the remembered preference.
  const [sort, setSort] = useState<SortPreference>(() => parseSort(params.get('sort')) ?? loadSort())

  const update = useCallback(
    (changes: Record<string, string>) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          for (const [key, value] of Object.entries(changes)) {
            if (value) next.set(key, value)
            else next.delete(key)
          }
          if (!('page' in changes)) next.delete('page')
          return next
        },
        { replace: true },
      ),
    [setParams],
  )

  const changeSort = (next: SortPreference) => {
    setSort(next)
    saveSort(next)
    update({ sort: toSortParam(next) })
  }

  const onHeaderSort = (column: SortColumn) =>
    changeSort(
      sort.column === column
        ? { column, direction: sort.direction === 'asc' ? 'desc' : 'asc' }
        : { column, direction: FIRST_DIRECTION[column] },
    )

  const [searchInput, setSearchInput] = useState(search)
  useEffect(() => {
    const term = searchInput.trim()
    if (term === search) return
    const handle = setTimeout(() => update({ search: term }), 300)
    return () => clearTimeout(handle)
  }, [searchInput, search, update])

  // An inverted range isn't sent; the inline message explains why.
  const rangeInvalid = !!(dateFrom && dateTo && dateFrom > dateTo)

  // The active filters + sort, exactly as sent to the list (and to the CSV export).
  const filterParams: Omit<InvoiceListParams, 'page' | 'page_size'> = {
    archived: archived || undefined,
    direction: direction || undefined,
    search: search || undefined,
    party_id: partyId || undefined,
    ...status.filter,
    date_from: (!rangeInvalid && dateFrom) || undefined,
    date_to: (!rangeInvalid && dateTo) || undefined,
    sort: toSortParam(sort),
  }
  const { data, isPending, isError, error, isPlaceholderData } = useInvoices({
    ...filterParams,
    page,
    page_size: PAGE_SIZE,
  })

  const onExport = async () => {
    setExporting(true)
    setToast(null)
    try {
      await exportInvoicesCsv(filterParams)
    } catch {
      setToast('Export failed — please try again')
    } finally {
      setExporting(false)
    }
  }
  const total = data?.meta.total ?? 0
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const filtered = !!(search || direction || status.key || dateFrom || dateTo || partyId)
  const isEmpty = !isPending && !isError && data.data.length === 0

  const sortHeader = (column: SortColumn, label: string, className?: string) => {
    const active = sort.column === column
    return (
      <th
        className={className}
        aria-sort={active ? (sort.direction === 'asc' ? 'ascending' : 'descending') : 'none'}
      >
        <button type="button" className="th-sort" onClick={() => onHeaderSort(column)}>
          {label}
          <span aria-hidden="true" className={active ? 'sort-arrow' : 'sort-arrow sort-arrow-idle'}>
            {active && sort.direction === 'asc' ? '▲' : '▼'}
          </span>
        </button>
      </th>
    )
  }

  return (
    <>
      <div className="page-header">
        <h1>Invoices</h1>
        <div className="actions">
          <button
            type="button"
            className="btn-secondary"
            onClick={onExport}
            disabled={exporting}
            title="Download the invoices matching the current filters"
          >
            {exporting && <span className="spinner" aria-hidden="true" />}
            {exporting ? 'Exporting…' : 'Export CSV'}
          </button>
          <button type="button" className="btn-secondary" onClick={() => setShowUpload((s) => !s)}>
            {showUpload ? 'Close upload' : 'Upload invoice'}
          </button>
          <Link to="/invoices/new" className="btn-primary">
            Create invoice
          </Link>
        </div>
      </div>

      {(showUpload || (isEmpty && !filtered && !archived)) && <UploadPanel />}

      <div className="list-filters">
        {/* Row 1: status chips */}
        <div className="chip-bar" role="group" aria-label="Filter by status">
          {STATUS_CHIPS.map((chip) => (
            <button
              key={chip.key || 'all'}
              type="button"
              className="chip"
              aria-pressed={status.key === chip.key}
              onClick={() => update({ status: chip.key })}
            >
              {chip.label}
            </button>
          ))}
        </div>

        {/* Row 2: archive, direction, search, date range, sort */}
        <div className="filter-row">
          <div className="segmented" role="group" aria-label="Archive status">
            <button type="button" aria-pressed={!archived} onClick={() => update({ archived: '' })}>
              Active
            </button>
            <button type="button" aria-pressed={archived} onClick={() => update({ archived: 'true' })}>
              Archived
            </button>
          </div>
          <div className="segmented" role="group" aria-label="Direction">
            {DIRECTION_TABS.map((tab) => (
              <button
                key={tab.value || 'all'}
                type="button"
                aria-pressed={direction === tab.value}
                onClick={() => update({ direction: tab.value })}
              >
                {tab.label}
              </button>
            ))}
          </div>
          <PartyFilter value={partyId} onChange={(id) => update({ party_id: id })} />
          <input
            type="search"
            className="search-input filter-search"
            placeholder="Search number, party or description…"
            aria-label="Search invoices"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
          />
          <div className="date-range" role="group" aria-label="Invoice date range">
            <input
              type="date"
              aria-label="From date"
              title="Invoice date from"
              value={dateFrom}
              max={dateTo || undefined}
              aria-invalid={rangeInvalid}
              onChange={(e) => update({ date_from: e.target.value })}
            />
            <span className="muted small" aria-hidden="true">
              –
            </span>
            <input
              type="date"
              aria-label="To date"
              title="Invoice date to"
              value={dateTo}
              min={dateFrom || undefined}
              aria-invalid={rangeInvalid}
              onChange={(e) => update({ date_to: e.target.value })}
            />
            {(dateFrom || dateTo) && (
              <button
                type="button"
                className="btn-link small"
                onClick={() => update({ date_from: '', date_to: '' })}
              >
                Clear
              </button>
            )}
          </div>
          <select
            className="filter-select"
            aria-label="Sort invoices"
            value={toSortParam(sort)}
            onChange={(e) => {
              const next = parseSort(e.target.value)
              if (next) changeSort(next)
            }}
          >
            {SORT_OPTIONS.map((o) => (
              <option key={o.value} value={o.value}>
                {o.label}
              </option>
            ))}
          </select>
        </div>
        {rangeInvalid && (
          <small className="field-error" role="alert">
            "To" must be on or after "From".
          </small>
        )}
      </div>

      {restore.error && <p className="form-error">{errorMessage(restore.error)}</p>}

      {isPending ? (
        <p className="muted">Loading…</p>
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : data.data.length === 0 ? (
        <div className="empty-state">
          <p>
            {filtered
              ? 'No invoices match these filters.'
              : archived
                ? 'No archived invoices.'
                : 'No invoices yet — upload one to get started.'}
          </p>
        </div>
      ) : (
        <>
          <div className="table-wrap" style={{ opacity: isPlaceholderData ? 0.6 : 1 }}>
            <table className="table invoice-table">
              <thead>
                <tr>
                  {sortHeader('invoice_number', 'Invoice #')}
                  {sortHeader('party__display_name', 'Party')}
                  <th>Dir.</th>
                  {sortHeader('invoice_date', 'Date', 'hide-sm')}
                  {sortHeader('due_date', 'Due')}
                  {sortHeader('total_paise', 'Total', 'num')}
                  <th>Status</th>
                  <th aria-label="Actions" />
                </tr>
              </thead>
              <tbody>
                {data.data.map((inv) => {
                  const hint = timingHint(inv, today)
                  return (
                    <tr
                      key={inv.id}
                      className={`row-link${inv.is_archived ? ' row-archived' : ''}${
                        openMenuId === inv.id ? ' row-menu-open' : ''
                      }`}
                      onClick={() => navigate(`/invoices/${inv.id}`)}
                    >
                      <td>
                        <Link
                          to={`/invoices/${inv.id}`}
                          className="invoice-link"
                          onClick={(e) => e.stopPropagation()}
                        >
                          {inv.invoice_number || <span className="muted">(no number)</span>}
                        </Link>
                        {inv.is_duplicate_flag && (
                          <span className="badge status-duplicate" title="Possible duplicate">
                            Duplicate?
                          </span>
                        )}
                      </td>
                      <td>{inv.party?.display_name ?? '—'}</td>
                      <td>
                        <DirectionBadge direction={inv.direction} />
                      </td>
                      <td className="hide-sm">{formatDate(inv.invoice_date)}</td>
                      <td>
                        {formatDate(inv.due_date)}
                        {hint && (
                          <div className={`timing-hint timing-hint-${inv.timing_status}`}>{hint}</div>
                        )}
                      </td>
                      <td className="num">
                        {formatAmount(inv.total, inv.currency)}
                        <PaymentProgress invoice={inv} />
                      </td>
                      <td>
                        <DisplayStatusBadge badge={inv.display_badge} />
                      </td>
                      <td className="row-actions">
                        <RowActionsMenu
                          invoice={inv}
                          open={openMenuId === inv.id}
                          onToggle={() => setOpenMenuId((id) => (id === inv.id ? null : inv.id))}
                          onAction={(action) => onRowAction(inv, action)}
                        />
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
          <div className="pagination">
            <span className="muted small">
              {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)} of {total}
            </span>
            <button
              type="button"
              className="btn-secondary"
              disabled={page <= 1}
              onClick={() => update({ page: String(page - 1) })}
            >
              Previous
            </button>
            <button
              type="button"
              className="btn-secondary"
              disabled={page >= pageCount}
              onClick={() => update({ page: String(page + 1) })}
            >
              Next
            </button>
          </div>
        </>
      )}

      {toast && <Toast message={toast} onDismiss={dismissToast} />}

      {/* Rendered once, outside the table, so modal clicks never reach a row. */}
      <InvoiceActionDialogs dialog={dialog} onClose={() => setDialog(null)} />
    </>
  )
}
