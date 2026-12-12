import type { HTMLAttributes, ReactNode } from 'react'

/** White panel with a hairline border and 8px radius. No shadow, no hover. */
export function Card({
  padded = false,
  className = '',
  children,
  ...rest
}: HTMLAttributes<HTMLElement> & { padded?: boolean }) {
  return (
    <section className={['ui-card', padded ? 'ui-card-pad' : '', className].filter(Boolean).join(' ')} {...rest}>
      {children}
    </section>
  )
}

/** Card title row: 14px title, optional 11px subtitle, actions on the right. */
export function CardHeader({
  title,
  subtitle,
  actions,
  flush = false,
  titleId,
}: {
  title: ReactNode
  subtitle?: ReactNode
  actions?: ReactNode
  /** No divider under the header (e.g. charts). */
  flush?: boolean
  titleId?: string
}) {
  return (
    <header className={`ui-card-header${flush ? ' flush' : ''}`}>
      <div>
        <h2 className="ui-card-title" id={titleId}>
          {title}
        </h2>
        {subtitle && <p className="ui-card-subtitle">{subtitle}</p>}
      </div>
      {actions && <div className="ui-card-actions">{actions}</div>}
    </header>
  )
}

export function CardBody({ className = '', children }: { className?: string; children: ReactNode }) {
  return <div className={`ui-card-body ${className}`.trim()}>{children}</div>
}
