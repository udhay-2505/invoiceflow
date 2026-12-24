import { useCallback, useEffect, useState } from 'react'
import { ImportPartiesDialog } from '../../components/import/ImportTables'
import { useMe } from '../../hooks/useAuth'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { useCustomTypes, useParties } from '../../hooks/useParties'
import type { PartyType } from '../../types/api'
import { partyTypeLabel } from './labels'
import { ActionsMenu } from '../../components/shared/ActionsMenu'
import { Toast } from '../../components/shared/Toast'
import { Search, Users } from 'lucide-react'
import { EmptyState } from '../../components/ui/EmptyState'
import { SkeletonTable } from '../../components/ui/Skeleton'

const PAGE_SIZE = 20

const TYPE_TABS: { value: '' | PartyType; label: string }[] = [
  { value: '', label: 'All' },
  { value: 'customer', label: 'Customers' },
  { value: 'supplier', label: 'Suppliers' },
  { value: 'other', label: 'Other' },
]

export default function PartyListPage() {
  const [toast, setToast] = useState<string | null>(null)
  const [showImport, setShowImport] = useState(false)
  const canEdit = useMe().data?.role !== 'member' // UI hint; the server enforces roles
  const dismissToast = useCallback(() => setToast(null), [])
  const copyLink = async (path: string) => {
    const url = `${window.location.origin}${path}`
    try {
      await navigator.clipboard.writeText(url)
      setToast('Portal link copied to the clipboard.')
    } catch {
      setToast(`Copy failed. The link is: ${url}`)
    }
  }
  const navigate = useNavigate()
  const [params, setParams] = useSearchParams()
  const type = (params.get('type') ?? '') as '' | PartyType
  const archived = params.get('archived') === 'true'
  const customType = params.get('custom_type') ?? ''
  const search = params.get('search') ?? ''
  const page = Math.max(1, Number(params.get('page')) || 1)

  const update = useCallback(
    (changes: Record<string, string>) =>
      setParams(
        (prev) => {
          const next = new URLSearchParams(prev)
          for (const [key, value] of Object.entries(changes)) {
            if (value) next.set(key, value)
            else next.delete(key)
          }
          if (!('page' in changes)) next.delete('page') // filters reset to page 1
          return next
        },
        { replace: true },
      ),
    [setParams],
  )

  // Debounce the search box into the URL.
  const [searchInput, setSearchInput] = useState(search)
  useEffect(() => {
    const term = searchInput.trim()
    if (term === search) return
    const handle = setTimeout(() => update({ search: term }), 300)
    return () => clearTimeout(handle)
  }, [searchInput, search, update])

  const { data, isPending, isError, error, isPlaceholderData } = useParties({
    type: type || undefined,
    custom_type: type === 'other' && customType ? customType : undefined,
    is_archived: archived,
    search: search || undefined,
    page,
    page_size: PAGE_SIZE,
  })
  const customTypes = useCustomTypes().data ?? []
  const total = data?.meta.total ?? 0
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE))

  return (
    <>
      <div className="page-header">
        <h1>Customers &amp; suppliers</h1>
        <div className="page-header-actions">
          {canEdit && (
            <button type="button" className="btn-secondary" onClick={() => setShowImport(true)} aria-haspopup="dialog">
              Import
            </button>
          )}
          <Link to="/parties/new" className="btn-primary">
            Add party
          </Link>
        </div>
      </div>
      {showImport && <ImportPartiesDialog onClose={() => setShowImport(false)} />}

      <div className="toolbar">
        <div className="segmented" role="group" aria-label="Party type">
          {TYPE_TABS.map((tab) => (
            <button
              key={tab.value || 'all'}
              type="button"
              aria-pressed={type === tab.value}
              onClick={() => update({ type: tab.value, custom_type: '' })}
            >
              {tab.label}
            </button>
          ))}
        </div>
        <div className="segmented" role="group" aria-label="Archive status">
          <button type="button" aria-pressed={!archived} onClick={() => update({ archived: '' })}>
            Active
          </button>
          <button
            type="button"
            aria-pressed={archived}
            onClick={() => update({ archived: 'true' })}
          >
            Archived
          </button>
        </div>
        {type === 'other' && customTypes.length > 0 && (
          <select
            className="filter-select"
            aria-label="Custom party type"
            value={customType}
            onChange={(e) => update({ custom_type: e.target.value })}
          >
            <option value="">All other types</option>
            {customTypes.map((t) => (
              <option key={t} value={t}>
                {t}
              </option>
            ))}
          </select>
        )}
        <input
          type="search"
          className="search-input"
          placeholder="Search by name or type…"
          aria-label="Search parties by name or custom type"
          value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
        />
      </div>

      {isPending ? (
        <SkeletonTable rows={6} columns={5} label="Loading parties" />
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : data.data.length === 0 ? (
        <div className="ui-card">
          {search || type || customType ? (
            <EmptyState icon={Search} title="No parties match these filters" body="Try a different type or search." />
          ) : archived ? (
            <EmptyState icon={Users} title="No archived parties" body="Archived customers and suppliers appear here." />
          ) : (
            <EmptyState
              icon={Users}
              title="No customers or suppliers yet"
              body="Add the businesses you invoice and buy from."
              action={
                <Link to="/parties/new" className="btn-primary">
                  Add party
                </Link>
              }
            />
          )}
        </div>
      ) : (
        <>
          <div className={`table-wrap${isPlaceholderData ? " is-refreshing" : ""}`}>
            <table className="table parties-table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Type</th>
                  <th className="hide-sm">Contact</th>
                  <th className="hide-sm">Email</th>
                  <th className="hide-sm">Phone</th>
                  <th>Portal</th>
                  <th>
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.data.map((party) => (
                  <tr
                    key={party.id}
                    className="row-link"
                    onClick={() => navigate(`/parties/${party.id}`)}
                  >
                    <td>
                      <Link to={`/parties/${party.id}`} onClick={(e) => e.stopPropagation()}>
                        {party.display_name}
                      </Link>
                      {party.company_name && (
                        <div className="muted small">{party.company_name}</div>
                      )}
                    </td>
                    <td>
                      <span
                        className={`badge badge-${party.type}`}
                        title={party.type === 'other' ? 'Other (custom type)' : undefined}
                      >
                        {partyTypeLabel(party)}
                      </span>
                    </td>
                    <td className="hide-sm">{party.contact_person || '—'}</td>
                    <td className="hide-sm">{party.email || '—'}</td>
                    <td className="hide-sm">{party.phone || '—'}</td>
                    <td>
                      {party.portal_url ? (
                        <span className="badge status-paid">Active</span>
                      ) : (
                        <span className="muted">—</span>
                      )}
                    </td>
                    <td className="row-actions-cell" onClick={(e) => e.stopPropagation()}>
                      <ActionsMenu
                        label={party.display_name}
                        actions={[
                          { key: 'view', label: 'View', onSelect: () => navigate(`/parties/${party.id}`) },
                          ...(party.portal_url
                            ? [{ key: 'copy', label: 'Copy Portal Link', onSelect: () => copyLink(party.portal_url!) }]
                            : []),
                        ]}
                      />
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
      {toast && <Toast message={toast} tone="success" onDismiss={dismissToast} />}
    </>
  )
}
