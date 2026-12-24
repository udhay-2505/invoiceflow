import { ChevronDown, Download, FileSpreadsheet, FileText, Plus, Search, SlidersHorizontal, Upload, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { exportInvoicesCsv } from '../../api/exports'
import type { InvoiceListParams } from '../../api/invoices'
import { errorMessage } from '../../api/client'
import { Topbar } from '../../components/layout/Topbar'
import { usePendingGeneratedInvoices } from '../../hooks/useRecurring'
import { InvoiceSectionTabs } from './InvoiceSectionTabs'
import { Badge } from '../../components/ui/Badge'
import { Button, ButtonLink } from '../../components/ui/Button'
import { EmptyState } from '../../components/ui/EmptyState'
import { SkeletonRows } from '../../components/ui/Skeleton'
import { Toast } from '../../components/ui/Toast'
import { useMe } from '../../hooks/useAuth'
import { useInvoices, useSetInvoiceArchived } from '../../hooks/useInvoices'
import type { Invoice, InvoiceDirection } from '../../types/api'
import { formatDate } from '../../utils/format'
import '../../styles/pages/invoices.css'
import { DirectionBadge, DisplayStatusBadge, PaymentProgress } from './components'
import { ExportInvoicesDialog } from './ExportInvoicesDialog'
import { ImportInvoicesDialog } from '../../components/import/ImportTables'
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
  { key: 'partially_paid', label: 'Partially paid', filter: { payment_status: 'partially_paid' } },
  { key: 'paid', label: 'Paid', filter: { payment_status: 'paid' } },
  { key: 'overdue', label: 'Overdue', filter: { timing_status: 'overdue' } },
  { key: 'due_soon', label: 'Due soon', filter: { timing_status: 'due_soon' } },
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

/** "Filter ▾" button and its panel: party, date range, direction, sort, archived. */
function FilterMenu({ activeCount, children }: { activeCount: number; children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const wrapRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const onMouseDown = (event: MouseEvent) => {
      const target = event.target as Element | null
      if (wrapRef.current?.contains(target)) return
      // The party picker's list renders inside the panel; date pickers are native.
      setOpen(false)
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', onMouseDown)
    document.addEventListener('keydown', onKeyDown)
    return () => {
      document.removeEventListener('mousedown', onMouseDown)
      document.removeEventListener('keydown', onKeyDown)
    }
  }, [open])
  return (
    <div className="filter-menu" ref={wrapRef}>
      <Button
        icon={<SlidersHorizontal size={14} aria-hidden="true" />}
        aria-expanded={open}
        aria-haspopup="dialog"
        onClick={() => setOpen((o) => !o)}
        className={activeCount ? 'has-filters' : undefined}
      >
        Filter
        {activeCount > 0 && <span className="filter-count">{activeCount}</span>}
        <ChevronDown size={14} aria-hidden="true" />
      </Button>
      {open && (
        <div className="ui-popover filter-panel" role="dialog" aria-label="Filters">
          {children}
        </div>
      )}
    </div>
  )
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
  const [showExport, setShowExport] = useState(false)
  const [showImport, setShowImport] = useState(false)
  const canEdit = useMe().data?.role !== 'member' // UI hint; the server enforces roles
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
  const advancedCount = [partyId, dateFrom || dateTo, direction, archived].filter(Boolean).length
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
      <Topbar
        title="Invoices"
        subtitle={data ? `${total} ${archived ? 'archived ' : ''}invoice${total === 1 ? '' : 's'}${filtered ? ' match these filters' : ''}` : undefined}
        actions={
          <>
            <Button
              icon={<Download size={14} aria-hidden="true" />}
              onClick={() => setShowExport(true)}
              loading={exporting}
              aria-haspopup="dialog"
              title="Download invoices as an Excel file"
            >
              {exporting ? 'Exporting…' : 'Export'}
            </Button>
            {canEdit && (
              <Button
                icon={<FileSpreadsheet size={14} aria-hidden="true" />}
                onClick={() => setShowImport(true)}
                aria-haspopup="dialog"
                title="Add invoices from an Excel file"
              >
                Import
              </Button>
            )}
            <Button icon={<Upload size={14} aria-hidden="true" />} onClick={() => setShowUpload((open) => !open)} aria-expanded={showUpload}>
              {showUpload ? 'Close upload' : 'Upload'}
            </Button>
            <ButtonLink to="/invoices/new" variant="primary" icon={<Plus size={14} aria-hidden="true" />}>
              Create invoice
            </ButtonLink>
          </>
        }
      />

      {showImport && <ImportInvoicesDialog onClose={() => setShowImport(false)} />}

      {showExport && (
        <ExportInvoicesDialog
          today={today}
          direction={direction}
          listStatus={status.key}
          onClose={() => setShowExport(false)}
          onExportCsv={onExport}
        />
      )}

      <InvoiceSectionTabs />
      <RecurringReviewBanner />

      {(showUpload || (isEmpty && !filtered && !archived)) && <UploadPanel />}

      <div className="list-toolbar">
        <div className="filter-pills" role="group" aria-label="Filter by status">
          {STATUS_CHIPS.map((chip) => (
            <button
              key={chip.key || 'all'}
              type="button"
              className="filter-pill"
              aria-pressed={status.key === chip.key}
              onClick={() => update({ status: chip.key })}
            >
              {chip.label}
            </button>
          ))}
        </div>
        <div className="list-toolbar-right">
          <label className="search-box">
            <Search size={14} aria-hidden="true" />
            <input
              type="search"
              placeholder="Search number, party or description…"
              aria-label="Search invoices"
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
            />
          </label>
          <FilterMenu activeCount={advancedCount}>
            <div className="filter-field">
              <span className="ui-label">Party</span>
              <PartyFilter value={partyId} onChange={(id) => update({ party_id: id })} />
            </div>
            <div className="filter-field">
              <span className="ui-label" id="date-range-label">
                Invoice date
              </span>
              <div className="date-range" role="group" aria-labelledby="date-range-label">
                <input
                  type="date"
                  aria-label="From date"
                  value={dateFrom}
                  max={dateTo || undefined}
                  aria-invalid={rangeInvalid}
                  onChange={(e) => update({ date_from: e.target.value })}
                />
                <span className="muted" aria-hidden="true">
                  –
                </span>
                <input
                  type="date"
                  aria-label="To date"
                  value={dateTo}
                  min={dateFrom || undefined}
                  aria-invalid={rangeInvalid}
                  onChange={(e) => update({ date_to: e.target.value })}
                />
              </div>
              {rangeInvalid && (
                <small className="field-error" role="alert">
                  "To" must be on or after "From".
                </small>
              )}
            </div>
            <div className="filter-field">
              <span className="ui-label" id="direction-label">
                Direction
              </span>
              <div className="segmented-flat" role="group" aria-labelledby="direction-label">
                {DIRECTION_TABS.map((tab) => (
                  <button key={tab.value || 'all'} type="button" aria-pressed={direction === tab.value} onClick={() => update({ direction: tab.value })}>
                    {tab.label}
                  </button>
                ))}
              </div>
            </div>
            <div className="filter-field">
              <label className="ui-label" htmlFor="invoice-sort">
                Sort by
              </label>
              <select
                id="invoice-sort"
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
            <label className="filter-check">
              <input type="checkbox" checked={archived} onChange={(e) => update({ archived: e.target.checked ? 'true' : '' })} />
              Show archived invoices
            </label>
            {advancedCount > 0 && (
              <button
                type="button"
                className="btn-link filter-clear"
                onClick={() => update({ party_id: '', date_from: '', date_to: '', direction: '', archived: '' })}
              >
                Clear filters
              </button>
            )}
          </FilterMenu>
        </div>
      </div>

      {(partyId || archived) && (
        <div className="active-filters">
          {archived && (
            <button type="button" className="filter-tag" onClick={() => update({ archived: '' })}>
              Archived <X size={12} aria-label="Remove" />
            </button>
          )}
          {partyId && (
            <button type="button" className="filter-tag" onClick={() => update({ party_id: '' })}>
              Party filter on <X size={12} aria-label="Remove" />
            </button>
          )}
        </div>
      )}

      {restore.error && <p className="form-error">{errorMessage(restore.error)}</p>}

      {isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : isEmpty ? (
        <div className="ui-card">
          {filtered || archived ? (
            <EmptyState
              icon={Search}
              title={archived && !filtered ? 'No archived invoices' : 'No invoices match these filters'}
              body={archived && !filtered ? 'Archived invoices appear here.' : 'Try a different status, search or filter.'}
            />
          ) : (
            <EmptyState
              icon={FileText}
              title="No invoices yet"
              body="Create your first invoice or upload one."
              action={
                <ButtonLink to="/invoices/new" variant="primary" icon={<Plus size={14} aria-hidden="true" />}>
                  Create invoice
                </ButtonLink>
              }
            />
          )}
        </div>
      ) : (
        <div className="ui-card list-card">
          <div className={`table-scroll${isPlaceholderData ? ' is-refreshing' : ''}`}>
            <table className="ui-table invoice-table">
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
                {isPending ? (
                  <SkeletonRows rows={8} columns={8} />
                ) : (
                  data.data.map((inv) => {
                  const hint = timingHint(inv, today)
                  return (
                    <tr
                      key={inv.id}
                      className={`is-clickable${inv.is_archived ? ' row-archived' : ''}${
                        openMenuId === inv.id ? ' row-menu-open' : ''
                      }`}
                      onClick={() => navigate(`/invoices/${inv.id}`)}
                    >
                      <td>
                        <Link
                          to={`/invoices/${inv.id}`}
                          className="row-link"
                          onClick={(e) => e.stopPropagation()}
                        >
                          {inv.display_number || inv.invoice_number || <span className="muted">(no number)</span>}
                        </Link>
                        {inv.is_duplicate_flag && (
                          <Badge tone="warning" className="dup-badge" title="Possible duplicate">
                            Duplicate?
                          </Badge>
                        )}
                        {inv.invoice_type === 'shipping' && (
                          <Badge tone="info" className="dup-badge" title="Shipping invoice">
                            Shipping
                          </Badge>
                        )}
                      </td>
                      <td>{inv.party?.display_name ?? '—'}</td>
                      <td>
                        <DirectionBadge direction={inv.direction} />
                      </td>
                      <td className="hide-sm">{formatDate(inv.invoice_date)}</td>
                      <td>
                        <span className="cell-date">{formatDate(inv.due_date)}</span>
                        {hint && <span className={`cell-caption timing-${inv.timing_status}`}>{hint}</span>}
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
                  })
                )}
              </tbody>
            </table>
          </div>
          {data && total > 0 && (
            <div className="pagination-bar">
              <span className="pagination-range">
                {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)} of {total}
              </span>
              <div className="pagination-buttons">
                <Button size="sm" disabled={page <= 1} onClick={() => update({ page: String(page - 1) })}>
                  Previous
                </Button>
                <Button size="sm" disabled={page >= pageCount} onClick={() => update({ page: String(page + 1) })}>
                  Next
                </Button>
              </div>
            </div>
          )}
        </div>
      )}

      {toast && <Toast message={toast} onDismiss={dismissToast} />}

      {/* Rendered once, outside the table, so modal clicks never reach a row. */}
      <InvoiceActionDialogs dialog={dialog} onClose={() => setDialog(null)} />
    </>
  )
}

/** Generated recurring invoices wait for review; point to them from the main list. */
function RecurringReviewBanner() {
  const count = usePendingGeneratedInvoices().data?.length ?? 0
  if (!count) return null
  return (
    <p className="info-banner" role="status">
      {count} recurring invoice{count === 1 ? ' was' : 's were'} generated and{' '}
      {count === 1 ? 'needs' : 'need'} review.{' '}
      <Link to="/invoices/recurring">Review {count === 1 ? 'it' : 'them'}</Link>
    </p>
  )
}
