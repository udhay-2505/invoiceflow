import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import type { ExpenseListParams } from '../../api/expenses'
import { errorMessage } from '../../api/client'
import { useMe } from '../../hooks/useAuth'
import { useExpenses } from '../../hooks/useExpenses'
import type { ExpenseCategory, ExpensePaymentMethod } from '../../types/api'
import { formatDate } from '../../utils/dates'
import { formatAmount } from '../invoices/format'
import { CATEGORIES, CATEGORY_LABELS, METHODS, METHOD_LABELS } from './constants'
import { ExpenseFormModal } from './ExpenseFormModal'
import { Receipt, Search } from 'lucide-react'
import { EmptyState } from '../../components/ui/EmptyState'
import { SkeletonTable } from '../../components/ui/Skeleton'

const PAGE_SIZE = 20
const SORTS: {
  value: NonNullable<ExpenseListParams['ordering']>
  label: string
}[] = [
  { value: '-date', label: 'Newest first' },
  { value: 'date', label: 'Oldest first' },
  { value: '-total', label: 'Highest total' },
  { value: 'total', label: 'Lowest total' },
]

/** /expenses — the workspace's expenses with filters and a running total. */
export default function ExpenseListPage() {
  const navigate = useNavigate()
  const canEdit = useMe().data?.role !== 'member' // UI hint; the server enforces roles
  const [category, setCategory] = useState<ExpenseCategory | ''>('')
  const [method, setMethod] = useState<ExpensePaymentMethod | ''>('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [searchInput, setSearchInput] = useState('')
  const [search, setSearch] = useState('')
  const [ordering, setOrdering] = useState<NonNullable<ExpenseListParams['ordering']>>('-date')
  const [page, setPage] = useState(1)
  const [adding, setAdding] = useState(false)

  useEffect(() => {
    const handle = setTimeout(() => {
      setSearch(searchInput.trim())
      setPage(1)
    }, 300)
    return () => clearTimeout(handle)
  }, [searchInput])

  const rangeInvalid = Boolean(dateFrom && dateTo && dateFrom > dateTo)
  const { data, isPending, isError, error, isFetching } = useExpenses({
    category,
    payment_method: method,
    date_from: rangeInvalid ? '' : dateFrom,
    date_to: rangeInvalid ? '' : dateTo,
    search,
    ordering,
    page,
  })
  const total = data?.meta.total ?? 0
  const pages = Math.max(1, Math.ceil(total / PAGE_SIZE))
  const filtered = Boolean(category || method || dateFrom || dateTo || search)
  const reset =
    <T,>(setter: (v: T) => void) =>
    (value: T) => {
      setter(value)
      setPage(1)
    }

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Expenses</h1>
          <p className="muted">Your business costs: bills, purchases and running expenses.</p>
        </div>
        {canEdit && (
          <button type="button" className="btn-primary" onClick={() => setAdding(true)}>
            Add expense
          </button>
        )}
      </div>

      <div className="list-filters">
        <div className="filter-row">
          <select
            className="filter-select"
            aria-label="Category"
            value={category}
            onChange={(e) => reset(setCategory)(e.target.value as ExpenseCategory | '')}
          >
            <option value="">All categories</option>
            {CATEGORIES.map((c) => (
              <option key={c} value={c}>
                {CATEGORY_LABELS[c]}
              </option>
            ))}
          </select>
          <select
            className="filter-select"
            aria-label="Payment method"
            value={method}
            onChange={(e) => reset(setMethod)(e.target.value as ExpensePaymentMethod | '')}
          >
            <option value="">All methods</option>
            {METHODS.map((m) => (
              <option key={m} value={m}>
                {METHOD_LABELS[m]}
              </option>
            ))}
          </select>
          <div className="date-range" role="group" aria-label="Expense date range">
            <input
              type="date"
              aria-label="From date"
              value={dateFrom}
              max={dateTo || undefined}
              aria-invalid={rangeInvalid}
              onChange={(e) => reset(setDateFrom)(e.target.value)}
            />
            <span className="muted small" aria-hidden="true">
              –
            </span>
            <input
              type="date"
              aria-label="To date"
              value={dateTo}
              min={dateFrom || undefined}
              aria-invalid={rangeInvalid}
              onChange={(e) => reset(setDateTo)(e.target.value)}
            />
          </div>
          <input
            type="search"
            className="search-input filter-search"
            placeholder="Search title or vendor…"
            aria-label="Search expenses"
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
          />
          <select
            className="filter-select"
            aria-label="Sort expenses"
            value={ordering}
            onChange={(e) => reset(setOrdering)(e.target.value as NonNullable<ExpenseListParams['ordering']>)}
          >
            {SORTS.map((s) => (
              <option key={s.value} value={s.value}>
                {s.label}
              </option>
            ))}
          </select>
          {filtered && (
            <button
              type="button"
              className="btn-link small"
              onClick={() => {
                setCategory('')
                setMethod('')
                setDateFrom('')
                setDateTo('')
                setSearchInput('')
                setSearch('')
                setPage(1)
              }}
            >
              Clear filters
            </button>
          )}
        </div>
        {rangeInvalid && <p className="field-error">The "from" date must be on or before the "to" date.</p>}
      </div>

      {isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : isPending ? (
        <SkeletonTable rows={6} columns={6} label="Loading expenses" />
      ) : data.data.length === 0 ? (
        <div className="ui-card">
          <EmptyState
            icon={filtered ? Search : Receipt}
            title={filtered ? 'No expenses match these filters' : 'No expenses yet'}
            body={filtered ? 'Try a different category, date or search.' : 'Record bills, purchases and running costs to track spending.'}
            action={
              !filtered && canEdit ? (
                <button type="button" className="btn-primary" onClick={() => setAdding(true)}>
                  Add expense
                </button>
              ) : undefined
            }
          />
        </div>
      ) : (
        <div className={`table-wrap${isFetching ? ' is-refreshing' : ''}`} aria-busy={isFetching}>
          <table className="table table-clickable expense-table">
            <thead>
              <tr>
                <th scope="col">Date</th>
                <th scope="col">Title</th>
                <th scope="col">Category</th>
                <th scope="col">Vendor</th>
                <th scope="col" className="num">
                  Amount
                </th>
                <th scope="col" className="num">
                  Tax
                </th>
                <th scope="col" className="num">
                  Total
                </th>
                <th scope="col">Method</th>
                <th scope="col" className="num">
                  Receipts
                </th>
                <th scope="col">
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.data.map((e) => (
                <tr
                  key={e.id}
                  tabIndex={0}
                  onClick={() => navigate(`/expenses/${e.id}`)}
                  onKeyDown={(ev) => {
                    if (ev.key === 'Enter') navigate(`/expenses/${e.id}`)
                  }}
                >
                  <td className="nowrap">{formatDate(e.date)}</td>
                  <td>
                    {e.title}
                    {e.is_billable && <span className="badge badge-billable">Billable</span>}
                  </td>
                  <td>{e.category_label}</td>
                  <td>{e.vendor_name || '—'}</td>
                  <td className="num">{formatAmount(e.amount, e.currency)}</td>
                  <td className="num">{formatAmount(e.tax, e.currency)}</td>
                  <td className="num strong">{formatAmount(e.total, e.currency)}</td>
                  <td>{METHOD_LABELS[e.payment_method]}</td>
                  <td className="num">{e.receipt_count || '—'}</td>
                  <td className="num">
                    <span className="btn-link small" aria-hidden="true">
                      View
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
            <tfoot className="totals-foot">
              <tr className="grand-total-row">
                <th scope="row" colSpan={6} className="num">
                  {total} expense{total === 1 ? '' : 's'}
                  {filtered ? ' (filtered)' : ''} · total
                </th>
                <td className="num">{formatAmount(data.meta.total_amount)}</td>
                <td colSpan={3} />
              </tr>
            </tfoot>
          </table>
        </div>
      )}

      {total > PAGE_SIZE && (
        <div className="pagination" aria-busy={isFetching}>
          <span className="muted small">
            Page {page} of {pages}
          </span>
          <button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>
            Previous
          </button>
          <button type="button" className="btn-secondary" disabled={page >= pages} onClick={() => setPage(page + 1)}>
            Next
          </button>
        </div>
      )}

      {adding && (
        <ExpenseFormModal
          expense={null}
          onClose={() => setAdding(false)}
          onSaved={(saved) => {
            setAdding(false)
            navigate(`/expenses/${saved.id}`)
          }}
        />
      )}
    </>
  )
}
