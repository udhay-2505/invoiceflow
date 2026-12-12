import type { ReactNode } from 'react'

export type BadgeTone = 'success' | 'warning' | 'neutral' | 'danger' | 'info' | 'accent'
export type PaymentBadgeStatus = 'paid' | 'partially_paid' | 'unpaid' | 'overdue' | 'overpaid'
export type TimingBadgeStatus = 'due_soon' | 'overdue' | 'not_due' | 'no_due_date'

const PAYMENT_LABELS: Record<PaymentBadgeStatus, string> = {
  paid: 'Paid',
  partially_paid: 'Partially paid',
  unpaid: 'Unpaid',
  overdue: 'Overdue',
  overpaid: 'Overpaid',
}

const TIMING_LABELS: Record<TimingBadgeStatus, string> = {
  due_soon: 'Due soon',
  overdue: 'Overdue',
  not_due: 'Not due',
  no_due_date: 'No due date',
}

/** Small square-cornered label (4px radius, 11px). */
export function Badge({
  tone = 'neutral',
  className = '',
  title,
  children,
}: {
  tone?: BadgeTone
  className?: string
  title?: string
  children: ReactNode
}) {
  return (
    <span className={`ui-badge ui-badge-${tone} ${className}`.trim()} title={title}>
      {children}
    </span>
  )
}

/** Payment status: paid / partially paid / unpaid / overdue / overpaid. */
export function PaymentBadge({ status, label }: { status: PaymentBadgeStatus | null | undefined; label?: string }) {
  if (!status) return <span className="muted">—</span>
  return <span className={`ui-badge ui-badge-${status}`}>{label ?? PAYMENT_LABELS[status]}</span>
}

/** Timing status: plain coloured text, no background. */
export function TimingLabel({ status, children }: { status: TimingBadgeStatus | null | undefined; children?: ReactNode }) {
  if (!status) return null
  return <span className={`ui-timing ui-timing-${status}`}>{children ?? TIMING_LABELS[status]}</span>
}

/** IN (receivable, green) or OUT (payable, red). */
export function DirectionTag({ direction }: { direction: 'incoming' | 'outgoing' }) {
  const incoming = direction === 'incoming'
  return (
    <span
      className={`ui-badge ui-badge-dir ${incoming ? 'ui-badge-success' : 'ui-badge-danger'}`}
      title={incoming ? 'Incoming (receivable)' : 'Outgoing (payable)'}
    >
      {incoming ? 'IN' : 'OUT'}
    </span>
  )
}
