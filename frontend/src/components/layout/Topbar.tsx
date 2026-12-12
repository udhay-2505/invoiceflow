import type { ReactNode } from 'react'

/**
 * Per-page header strip: 56px, white, hairline bottom border. Title (18px) and optional
 * subtitle on the left, the page's primary action(s) on the right.
 */
export function Topbar({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="topbar-page">
      <div className="topbar-titles">
        <h1 className="topbar-title">{title}</h1>
        {subtitle && <p className="topbar-subtitle">{subtitle}</p>}
      </div>
      {actions && <div className="topbar-actions">{actions}</div>}
    </header>
  )
}
