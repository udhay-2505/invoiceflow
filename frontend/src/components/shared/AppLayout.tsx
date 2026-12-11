import { useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { switchWorkspace } from '../../api/team'
import { useLogout, useMe } from '../../hooks/useAuth'
import { useWorkspaces } from '../../hooks/useTeam'
import { useInvoices } from '../../hooks/useInvoices'
import { ConsultantLauncher } from '../consultant/ConsultantLauncher'
import { useTaxRates, useWorkspaceSettings } from '../../hooks/useSettings'

/** Count of overdue, confirmed, non-archived invoices. Shares the invoice-list cache key,
 *  so any list invalidation (payments, confirm, archive…) refreshes it too. */
function OverdueBadge() {
  const { data } = useInvoices({ timing_status: 'overdue', page_size: 1 })
  const count = data?.meta.total ?? 0
  if (count === 0) return null
  return (
    <span className="nav-badge" aria-label={`${count} overdue`} title={`${count} overdue`}>
      {count > 99 ? '99+' : count}
    </span>
  )
}

/**
 * Top-left brand: the workspace's uploaded logo (Settings → Company Profile), or its name
 * when there's no logo or the image can't be loaded. The logo URL is versioned, so a new
 * upload shows immediately.
 */
function Brand({ name, logoUrl, loading }: { name: string; logoUrl: string | null; loading: boolean }) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null)
  if (loading) return <span className="brand" aria-hidden="true" /> // avoid a name→logo flash
  if (logoUrl && failedUrl !== logoUrl) {
    return (
      <span className="brand">
        <img src={logoUrl} alt={name} className="brand-logo" onError={() => setFailedUrl(logoUrl)} />
      </span>
    )
  }
  return <span className="brand">{name}</span>
}

/**
 * Workspace switcher (Phase 15): only when the user belongs to more than one workspace.
 * Switching changes the session's active workspace and reloads the app in it.
 */
function WorkspaceSwitcher() {
  const queryClient = useQueryClient()
  const { data: workspaces } = useWorkspaces()
  const [switching, setSwitching] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  if (!workspaces || workspaces.length <= 1) return null
  const active = workspaces.find((w) => w.is_active)
  return (
    <label className="workspace-switcher" title={problem ?? undefined}>
      <span className="visually-hidden">Workspace</span>
      <select
        value={active?.id ?? ''}
        disabled={switching}
        aria-invalid={!!problem}
        onChange={async (e) => {
          setSwitching(true)
          setProblem(null)
          try {
            await switchWorkspace(e.target.value)
            queryClient.clear()
            window.location.assign('/dashboard') // reload everything in the new workspace
          } catch (error) {
            setProblem(errorMessage(error))
            setSwitching(false)
          }
        }}
      >
        {workspaces.map((w) => (
          <option key={w.id} value={w.id}>
            {w.name}
            {w.role !== 'owner' ? ` (${w.role})` : ''}
          </option>
        ))}
      </select>
    </label>
  )
}

/** Shell for every logged-in page: top navigation plus the routed page. */
export function AppLayout() {
  const navigate = useNavigate()
  const { pathname } = useLocation()
  // "Settings" covers every settings tab, including the audit log at /audit-log.
  const inSettings = pathname.startsWith('/settings') || pathname.startsWith('/audit-log')
  const { data: user } = useMe()
  // Also prefetched for forms (default tax rate); the header uses its logo.
  const settings = useWorkspaceSettings()
  useTaxRates()
  const logoutMutation = useLogout()

  const onLogout = async () => {
    try {
      await logoutMutation.mutateAsync()
    } finally {
      navigate('/login', { replace: true })
    }
  }

  return (
    <div className="app">
      <header className="app-header">
        <Brand
          name={user?.workspace.name ?? 'InvoiceFlow'}
          logoUrl={settings.data?.logo_url ?? null}
          loading={settings.isPending}
        />
        <WorkspaceSwitcher />
        <nav className="app-nav">
          <NavLink to="/dashboard">Dashboard</NavLink>
          <NavLink to="/invoices">
            Invoices
            <OverdueBadge />
          </NavLink>
          <NavLink to="/estimates">Estimates</NavLink>
          <NavLink to="/expenses" className="nav-with-icon">
            <svg className="nav-icon-svg" viewBox="0 0 24 24" width="15" height="15" aria-hidden="true" focusable="false">
              <path
                d="M6 3h12v18l-3-2-3 2-3-2-3 2V3z M9 8h6 M9 12h6 M9 16h3"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.8"
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            </svg>
            Expenses
          </NavLink>
          <NavLink to="/parties">Parties</NavLink>
          <NavLink to="/items">Items</NavLink>
          <NavLink to="/reports">Reports</NavLink>
          {user?.features?.ai_consultant && (
            <NavLink to="/consultant" className="nav-with-icon">
              <span aria-hidden="true" className="nav-icon">
                ✦
              </span>
              Consultant
            </NavLink>
          )}
          <NavLink to="/settings" className={`nav-settings${inSettings ? ' active' : ''}`}>
            <span aria-hidden="true" className="nav-icon">
              ⚙
            </span>
            Settings
          </NavLink>
        </nav>
        <button type="button" className="btn-secondary" onClick={onLogout}>
          Log out
        </button>
      </header>
      {user?.role === 'member' && (
        // UI hint only: the server refuses every change from a member (403).
        <p className="view-only-banner" role="status">
          You have view-only access to {user.workspace.name}. Ask an owner if you need to make changes.
        </p>
      )}
      <main className="app-main">
        <Outlet />
      </main>
      <ConsultantLauncher />
    </div>
  )
}
