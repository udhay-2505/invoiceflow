import type { LucideIcon } from 'lucide-react'
import type { ReactNode } from 'react'

/** Centered empty state for lists: 32px slate icon, heading, body, optional CTA. */
export function EmptyState({
  icon: Icon,
  title,
  body,
  action,
}: {
  icon?: LucideIcon
  title: string
  body?: ReactNode
  action?: ReactNode
}) {
  return (
    <div className="ui-empty">
      {Icon && <Icon className="ui-empty-icon" size={32} strokeWidth={1.5} aria-hidden="true" />}
      <p className="ui-empty-title">{title}</p>
      {body && <p className="ui-empty-body">{body}</p>}
      {action && <div className="ui-empty-action">{action}</div>}
    </div>
  )
}
