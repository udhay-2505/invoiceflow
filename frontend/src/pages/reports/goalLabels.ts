import type { AlertSeverity, BusinessAlert, GoalPeriod, GoalStatus, GoalType, GoalUnit } from '../../types/reports'
import { isoDate } from '../../utils/dates'
import { formatINR } from '../../utils/money'

// --- goals -----------------------------------------------------------------------------------

export const GOAL_TYPES: { value: GoalType; label: string; unit: GoalUnit; period: GoalPeriod }[] = [
  { value: 'monthly_revenue', label: 'Monthly Revenue Target', unit: 'paise', period: 'monthly' },
  { value: 'quarterly_revenue', label: 'Quarterly Revenue Target', unit: 'paise', period: 'quarterly' },
  { value: 'annual_revenue', label: 'Annual Revenue Target', unit: 'paise', period: 'annual' },
  { value: 'collection_rate', label: 'Collection Rate (% paid on time)', unit: 'basis_points', period: 'monthly' },
  { value: 'new_clients', label: 'New Clients This Month', unit: 'count', period: 'monthly' },
  { value: 'overdue_reduction', label: 'Reduce Overdue Below Amount', unit: 'paise', period: 'one_time' },
]

export const GOAL_TYPE_LABELS = Object.fromEntries(GOAL_TYPES.map((t) => [t.value, t.label])) as Record<
  GoalType,
  string
>

export const PERIOD_LABELS: Record<GoalPeriod, string> = {
  monthly: 'Monthly',
  quarterly: 'Quarterly',
  annual: 'Annual',
  one_time: 'One Time',
}

export const GOAL_STATUS: Record<GoalStatus, { label: string; tone: 'good' | 'warn' | 'bad' | 'muted' }> = {
  achieved: { label: 'Achieved ✓', tone: 'good' },
  on_track: { label: 'On track', tone: 'warn' },
  behind: { label: 'Behind', tone: 'bad' },
  missed: { label: 'Missed', tone: 'bad' },
  not_started: { label: 'Not started', tone: 'muted' },
  no_data: { label: 'No data yet', tone: 'muted' },
}

export function unitOf(goalType: GoalType): GoalUnit {
  return GOAL_TYPES.find((t) => t.value === goalType)!.unit
}

/** A stored value (×100: paise, basis points or count × 100) for display. */
export function formatGoalValue(unit: GoalUnit, value: number): string {
  if (unit === 'basis_points') return `${(value / 100).toLocaleString('en-IN', { maximumFractionDigits: 2 })}%`
  if (unit === 'count') return Math.floor(value / 100).toLocaleString('en-IN')
  return formatINR(value)
}

/** "₹X of ₹Y", "X% of Y%" or "X of Y clients". */
export function goalProgressText(unit: GoalUnit, current: number, target: number): string {
  const text = `${formatGoalValue(unit, current)} of ${formatGoalValue(unit, target)}`
  return unit === 'count' ? `${text} clients` : text
}

function monthEnd(year: number, month0: number): Date {
  return new Date(Date.UTC(year, month0 + 1, 0))
}

/** Default start / end for a period, around `today` (YYYY-MM-DD): the current month, the
 * current GST quarter (Apr–Jun, Jul–Sep, Oct–Dec, Jan–Mar) or the Indian fiscal year
 * (Apr–Mar). One-time goals default to the rest of the month. */
export function periodDates(period: GoalPeriod, today: string): { start_date: string; end_date: string } {
  const [y, m] = today.split('-').map(Number)
  const month0 = m - 1
  const utc = (yy: number, mm0: number, d: number) => isoDate(new Date(Date.UTC(yy, mm0, d)))
  if (period === 'quarterly') {
    const q0 = Math.floor(month0 / 3) * 3
    return { start_date: utc(y, q0, 1), end_date: isoDate(monthEnd(y, q0 + 2)) }
  }
  if (period === 'annual') {
    const fy = month0 >= 3 ? y : y - 1
    return { start_date: utc(fy, 3, 1), end_date: utc(fy + 1, 2, 31) }
  }
  if (period === 'one_time') {
    return { start_date: today, end_date: isoDate(monthEnd(y, month0)) }
  }
  return { start_date: utc(y, month0, 1), end_date: isoDate(monthEnd(y, month0)) }
}

const MONTH = new Intl.DateTimeFormat('en-IN', { month: 'long', year: 'numeric', timeZone: 'UTC' })

/** Suggested label, e.g. "Hit ₹5,00,000 revenue in December 2026". */
export function suggestLabel(goalType: GoalType, target: string, startDate: string): string {
  const [y, m, d] = startDate.split('-').map(Number)
  const when = Number.isFinite(y) ? MONTH.format(new Date(Date.UTC(y, m - 1, d || 1))) : ''
  const amount = Number(target.replace(/[,\s₹%]/g, ''))
  const money = Number.isFinite(amount) && amount > 0 ? `₹${amount.toLocaleString('en-IN')}` : '₹—'
  switch (goalType) {
    case 'monthly_revenue':
      return `Hit ${money} revenue in ${when}`
    case 'quarterly_revenue':
      return `Hit ${money} revenue this quarter`
    case 'annual_revenue':
      return `Hit ${money} revenue this financial year`
    case 'collection_rate':
      return `Collect ${amount > 0 ? amount : '—'}% of invoices on time`
    case 'new_clients':
      return `Win ${amount > 0 ? amount : '—'} new client${amount === 1 ? '' : 's'} in ${when}`
    case 'overdue_reduction':
      return `Get overdue below ${money}`
  }
}

// --- alerts ----------------------------------------------------------------------------------

export const SEVERITY: Record<AlertSeverity, { label: string; icon: string }> = {
  critical: { label: 'Critical', icon: '✕' },
  warning: { label: 'Warning', icon: '!' },
  info: { label: 'Info', icon: 'i' },
}

export function alertLink(a: Pick<BusinessAlert, 'alert_type' | 'entity_type' | 'entity_id'>): string | null {
  if (a.entity_id) {
    if (a.entity_type === 'invoice') return `/invoices/${a.entity_id}`
    if (a.entity_type === 'estimate') return `/estimates/${a.entity_id}`
    if (a.entity_type === 'party') return `/parties/${a.entity_id}`
  }
  if (a.alert_type === 'cash_flow_warning') return '/reports?tab=cash-flow'
  if (a.alert_type === 'revenue_drop') return '/reports?tab=pl'
  if (a.alert_type === 'gst_quarter_closing') return '/reports?tab=gst'
  return null
}

const RELATIVE = new Intl.RelativeTimeFormat('en', { numeric: 'auto' })

export function timeAgo(iso: string, now: number): string {
  const seconds = Math.round((new Date(iso).getTime() - now) / 1000)
  const steps: [Intl.RelativeTimeFormatUnit, number][] = [
    ['day', 86400],
    ['hour', 3600],
    ['minute', 60],
  ]
  for (const [unit, size] of steps) {
    if (Math.abs(seconds) >= size) return RELATIVE.format(Math.trunc(seconds / size), unit)
  }
  return 'just now'
}
