import { NavLink, Outlet } from 'react-router-dom'
import { Topbar } from '../../components/layout/Topbar'
import '../../styles/pages/settings.css'

/** Settings sections, in the order of the Phase 18 spec. Branding lives in Company
 * profile (logo) and Invoice settings (PDF header, color, footer), payment terms in Invoice
 * defaults, integrations in Online payments. */
const SECTIONS = [
  ['/settings', 'Company profile'],
  ['/settings/invoice-settings', 'Invoice settings'],
  ['/settings/tax-rates', 'Tax rates'],
  ['/settings/invoice-defaults', 'Invoice defaults'],
  ['/settings/custom-fields', 'Custom fields'],
  ['/settings/team', 'Team'],
  ['/settings/reminders', 'Reminders'],
  ['/settings/online-payments', 'Online payments'],
  ['/settings/cash-flow', 'Cash flow'],
  ['/audit-log', 'Audit log'],
] as const

/** Shell for every settings page: "Settings" topbar, 180px section nav, content. */
export function SettingsLayout() {
  return (
    <div className="settings-page">
      <Topbar title="Settings" subtitle="Workspace, invoicing and team preferences" />
      <div className="settings-layout">
        <nav className="settings-nav" aria-label="Settings sections">
          {SECTIONS.map(([to, label]) => (
            <NavLink key={to} to={to} end className="settings-nav-link">
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="settings-content">
          <Outlet />
        </div>
      </div>
    </div>
  )
}
