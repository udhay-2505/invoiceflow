import { NavLink } from 'react-router-dom'

const TABS = [
  ['/settings', 'Company Profile'],
  ['/settings/invoice-defaults', 'Invoice Defaults'],
  ['/settings/tax-rates', 'Tax Rates'],
  ['/settings/reminders', 'Reminders'],
  ['/settings/cash-flow', 'Cash Flow'],
  ['/settings/custom-fields', 'Custom Fields'],
  ['/settings/online-payments', 'Online Payments'],
  ['/settings/team', 'Team'],
  ['/audit-log', 'Audit Log'],
] as const

/** Sub-navigation shared by every settings page. */
export function SettingsTabs() {
  return (
    <nav className="settings-tabs" aria-label="Settings">
      {TABS.map(([to, label]) => (
        <NavLink key={to} to={to} end>
          {label}
        </NavLink>
      ))}
    </nav>
  )
}
