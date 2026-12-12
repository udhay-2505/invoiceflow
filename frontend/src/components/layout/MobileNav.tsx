import { FileText, LayoutDashboard, LogOut, Menu, Plus, Users } from 'lucide-react'
import { useState } from 'react'
import { NavLink, useLocation } from 'react-router-dom'
import { isNavActive, NAV_ITEMS } from './navItems'

const PRIMARY = new Set(['/dashboard', '/invoices', '/parties'])

/** Bottom tab bar below 768px: Dashboard, Invoices, Create, Parties, More. */
export function MobileNav({
  attentionCount,
  consultantEnabled,
  onLogout,
}: {
  attentionCount: number
  consultantEnabled: boolean
  onLogout: () => void
}) {
  const { pathname } = useLocation()
  // The "More" menu belongs to the page it was opened on: navigating closes it.
  const [openOn, setOpenOn] = useState<string | null>(null)
  const moreOpen = openOn === pathname
  const setMoreOpen = (open: boolean) => setOpenOn(open ? pathname : null)
  const more = NAV_ITEMS.filter(
    (item): item is NonNullable<typeof item> =>
      item !== null && !PRIMARY.has(item.to) && (!item.consultant || consultantEnabled),
  )
  const moreActive = more.some((item) => isNavActive(item, pathname))
  return (
    <>
      {moreOpen && (
        <div className="mobile-more-backdrop" onClick={() => setMoreOpen(false)}>
          <div className="mobile-more ui-popover" role="menu" aria-label="More" onClick={(e) => e.stopPropagation()}>
            {more.map((item) => (
              <NavLink key={item.to} to={item.to} role="menuitem" className={() => `menu-item mobile-more-item${isNavActive(item, pathname) ? ' active' : ''}`}>
                <item.icon size={16} aria-hidden="true" />
                {item.label}
              </NavLink>
            ))}
            <button type="button" role="menuitem" className="menu-item mobile-more-item" onClick={onLogout}>
              <LogOut size={16} aria-hidden="true" />
              Log out
            </button>
          </div>
        </div>
      )}
      <nav className="mobile-nav" aria-label="Main navigation">
        <NavLink to="/dashboard" className="mobile-nav-link" aria-label="Dashboard">
          <LayoutDashboard size={20} aria-hidden="true" />
        </NavLink>
        <NavLink to="/invoices" end={false} className={() => `mobile-nav-link${pathname.startsWith('/invoices') && pathname !== '/invoices/new' ? ' active' : ''}`} aria-label="Invoices">
          <FileText size={20} aria-hidden="true" />
          {attentionCount > 0 && <span className="mobile-nav-dot" aria-label={`${attentionCount} overdue`} />}
        </NavLink>
        <NavLink to="/invoices/new" className="mobile-nav-link mobile-nav-create" aria-label="Create invoice">
          <Plus size={20} aria-hidden="true" />
        </NavLink>
        <NavLink to="/parties" className="mobile-nav-link" aria-label="Parties">
          <Users size={20} aria-hidden="true" />
        </NavLink>
        <button
          type="button"
          className={`mobile-nav-link${moreActive || moreOpen ? ' active' : ''}`}
          aria-label="More"
          aria-haspopup="menu"
          aria-expanded={moreOpen}
          onClick={() => setMoreOpen(!moreOpen)}
        >
          <Menu size={20} aria-hidden="true" />
        </button>
      </nav>
    </>
  )
}
