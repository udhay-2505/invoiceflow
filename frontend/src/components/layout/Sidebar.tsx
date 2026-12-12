import { LogOut } from 'lucide-react'
import { useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import type { User } from '../../types/api'
import { initials, isNavActive, NAV_ITEMS, ROLE_LABELS } from './navItems'
import { WorkspaceName } from './WorkspaceSwitcher'

/** "InvoiceBook" wordmark, or the workspace's uploaded logo when it has one. */
function Brand({ logoUrl, loading }: { logoUrl: string | null; loading: boolean }) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null)
  if (loading) return <span className="sidebar-wordmark" aria-hidden="true" /> // no wordmark→logo flash
  if (logoUrl && failedUrl !== logoUrl) {
    return <img src={logoUrl} alt="Company logo" className="sidebar-logo" onError={() => setFailedUrl(logoUrl)} />
  }
  return <span className="sidebar-wordmark">InvoiceBook</span>
}

/**
 * Fixed left navigation: 220px, icon-only (56px) below 1280px, hidden below 768px where
 * the bottom tab bar takes over.
 */
export function Sidebar({
  user,
  logoUrl,
  logoLoading,
  attentionCount,
  consultantEnabled,
  onLogout,
}: {
  user: User | undefined
  logoUrl: string | null
  logoLoading: boolean
  attentionCount: number
  consultantEnabled: boolean
  onLogout: () => void
}) {
  const { pathname } = useLocation()
  const items = NAV_ITEMS.filter((item) => item === null || !item.consultant || consultantEnabled)
  return (
    <aside className="sidebar" aria-label="Main navigation">
      <div className="sidebar-brand">
        <span className="sidebar-monogram" aria-hidden="true">
          IB
        </span>
        <div className="sidebar-brand-text">
          <Brand logoUrl={logoUrl} loading={logoLoading} />
          {user && <WorkspaceName name={user.workspace.name} />}
        </div>
      </div>
      <nav className="sidebar-nav">
        {items.map((item, index) =>
          item === null ? (
            <hr key={`divider-${index}`} className="sidebar-divider" />
          ) : (
            <NavLink
              key={item.to}
              to={item.to}
              className={() => `sidebar-link${isNavActive(item, pathname) ? ' active' : ''}`}
              aria-current={isNavActive(item, pathname) ? 'page' : undefined}
              title={item.label}
            >
              <item.icon size={16} strokeWidth={1.75} aria-hidden="true" className="sidebar-icon" />
              <span className="sidebar-label">{item.label}</span>
              {item.to === '/invoices' && attentionCount > 0 && (
                <span className="sidebar-badge" aria-label={`${attentionCount} overdue`} title={`${attentionCount} overdue`}>
                  {attentionCount > 99 ? '99+' : attentionCount}
                </span>
              )}
            </NavLink>
          ),
        )}
      </nav>
      <div className="sidebar-user">
        <span className="avatar" aria-hidden="true">
          {initials(user?.name || user?.email)}
        </span>
        <div className="sidebar-user-text">
          <span className="sidebar-user-name" title={user?.email}>
            {user?.name || user?.email || ' '}
          </span>
          <span className="sidebar-user-role">{user ? ROLE_LABELS[user.role] : ' '}</span>
        </div>
        <button type="button" className="ui-btn-icon sidebar-logout" aria-label="Log out" title="Log out" onClick={onLogout}>
          <LogOut size={15} aria-hidden="true" />
        </button>
      </div>
    </aside>
  )
}
