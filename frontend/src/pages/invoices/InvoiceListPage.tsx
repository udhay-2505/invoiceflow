import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { useInvoices } from '../../hooks/useInvoices'
import type { InvoiceDirection } from '../../types/api'
import { formatDate } from '../../utils/dates'
import { DirectionBadge, PaymentStatusBadge, TimingStatusBadge } from './components'
import { formatAmount } from './format'
import { UploadPanel } from './UploadPanel'

const PAGE_SIZE = 20

const DIRECTION_TABS: { value: '' | InvoiceDirection; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'incoming', label: 'Incoming' },
  { value: 'outgoing', label: 'Outgoing' },
]

const SORT_OPTIONS = [
  { value: '-invoice_date', label: 'Newest invoice date' },
  { value: 'invoice_date', label: 'Oldest invoice date' },
  { value: 'due_date', label: 'Due date (soonest)' },
  { value: '-due_date', label: 'Due date (latest)' },
  { value: '-total_paise', label: 'Total (highest)' },
  { value: 'total_paise', label: 'Total (lowest)' },
  { value: 'invoice_number', label: 'Invoice number' },
]

export default function InvoiceListPage() {
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const direction = (params.get('direction') ?? '') as '' | InvoiceDirection
  const search = params.get('search') ?? ''
  const sort = params.get('sort') ?? '-invoice_date'
  const page = Math.max(1, Number(params.get('page')) || 1)
  const [showUpload, setShowUpload] = useState(false)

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

  const [searchInput, setSearchInput] = useState(search)
  useEffect(() => {
    const term = searchInput.trim()
    if (term === search) return
    const handle = setTimeout(() => update({ search: term }), 300)
    return () => clearTimeout(handle)
  }, [searchInput, search, update])

  const { data, isPending, isError, error, isPlaceholderData } = useInvoices({
    direction: direction || undefined,
    search: search || undefined,
    sort,
    page,
    page_size: PAGE_SIZE,
  })
  const total = data?.meta.total ?? 0
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const filtered = !!(search || direction)
  const isEmpty = !isPending && !isError && data.data.length === 0

  return (
    <>
      <div className="page-header">
        <h1>Invoices</h1>
        <button type="button" className="btn-primary" onClick={() => setShowUpload((s) => !s)}>
          {showUpload ? 'Close upload' : 'Upload invoice'}
        </button>
      </div>

      {(showUpload || (isEmpty && !filtered)) && <UploadPanel />}

      <div className="toolbar">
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
        <select
          className="filter-select"
          aria-label="Sort invoices"
          value={sort}
          onChange={(e) => update({ sort: e.target.value })}
        >
          {SORT_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <input
          type="search"
          className="search-input"
          placeholder="Search invoice number or description…"
          aria-label="Search invoices"
          value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
        />
      </div>

      {isPending ? (
        <p className="muted">Loading…</p>
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : data.data.length === 0 ? (
        <div className="empty-state">
          <p>{filtered ? 'No invoices match these filters.' : 'No invoices yet — upload one to get started.'}</p>
        </div>
      ) : (
        <>
          <div className="table-wrap" style={{ opacity: isPlaceholderData ? 0.6 : 1 }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Invoice #</th>
                  <th>Party</th>
                  <th>Dir.</th>
                  <th className="hide-sm">Date</th>
                  <th className="hide-sm">Due</th>
                  <th className="num">Total</th>
                  <th>Payment</th>
                  <th>Timing</th>
                </tr>
              </thead>
              <tbody>
                {data.data.map((inv) => (
                  <tr key={inv.id} className="row-link" onClick={() => navigate(`/invoices/${inv.id}`)}>
                    <td>
                      <Link to={`/invoices/${inv.id}`} onClick={(e) => e.stopPropagation()}>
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
                    <td className="hide-sm">{formatDate(inv.due_date)}</td>
                    <td className="num">{formatAmount(inv.total, inv.currency)}</td>
                    <td>
                      <PaymentStatusBadge status={inv.payment_status} />
                    </td>
                    <td>
                      <TimingStatusBadge status={inv.timing_status} />
                    </td>
                  </tr>
                ))}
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
    </>
  )
}
