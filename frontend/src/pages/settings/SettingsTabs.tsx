import { NavLink } from 'react-router-dom'

/** Sub-navigation shared by the settings pages. */
export function SettingsTabs() {
  return (
    <nav className="settings-tabs" aria-label="Settings">
      <NavLink to="/settings/custom-fields">Custom fields</NavLink>
      <NavLink to="/audit-log">Audit log</NavLink>
    </nav>
  )
}
