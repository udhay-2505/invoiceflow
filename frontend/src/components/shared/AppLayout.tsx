import { useState } from 'react'
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useLogout, useMe } from '../../hooks/useAuth'
import { useInvoices } from '../../hooks/useInvoices'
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
        <nav className="app-nav">
          <NavLink to="/dashboard">Dashboard</NavLink>
          <NavLink to="/invoices">
            Invoices
            <OverdueBadge />
          </NavLink>
          <NavLink to="/estimates">Estimates</NavLink>
          <NavLink to="/parties">Parties</NavLink>
          <NavLink to="/items">Items</NavLink>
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
      <main className="app-main">
        <Outlet />
      </main>
    </div>
  )
}
