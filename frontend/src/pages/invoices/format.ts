import type {
  Invoice,
  InvoiceDirection,
  PaymentMethod,
  PaymentStatus,
  TimingStatus,
} from '../../types/api'
import { formatINRFromDecimal } from '../../utils/money'

export const PAYMENT_STATUS_LABELS: Record<PaymentStatus, string> = {
  unpaid: 'Unpaid',
  partially_paid: 'Partially paid',
  paid: 'Paid',
}

export const TIMING_STATUS_LABELS: Record<TimingStatus, string> = {
  overdue: 'Overdue',
  due_soon: 'Due soon',
  not_due: 'Not due',
  no_due_date: 'No due date',
}

export const DIRECTION_LABELS: Record<InvoiceDirection, string> = {
  incoming: 'Incoming (receivable)',
  outgoing: 'Outgoing (payable)',
}

/** ₹ amount for a decimal string; '—' when missing. Non-INR shows the code. */
export const PAYMENT_METHOD_LABELS: Record<PaymentMethod, string> = {
  cash: 'Cash',
  upi: 'UPI',
  bank_transfer: 'Bank Transfer',
  card: 'Card',
  cheque: 'Cheque',
  other: 'Other',
  online: 'Online (Razorpay)',
}

export function formatAmount(amount: string | null | undefined, currency = 'INR'): string {
  if (amount == null || amount === '') return '—'
  if (currency !== 'INR') return `${currency} ${amount}`
  try {
    return formatINRFromDecimal(amount)
  } catch {
    return amount
  }
}

/** "Due in 3 days" / "Overdue by 2 days" (detail responses only). */
export function dueHint(invoice: Invoice): string | null {
  if (invoice.days_overdue != null)
    return `Overdue by ${invoice.days_overdue} day${invoice.days_overdue === 1 ? '' : 's'}`
  if (invoice.days_until_due != null)
    return invoice.days_until_due === 0
      ? 'Due today'
      : `Due in ${invoice.days_until_due} day${invoice.days_until_due === 1 ? '' : 's'}`
  return null
}

/** True when payments have been recorded (amount_paid > "0.00"). Decides whether
 *  Delete is offered: invoices with payments can only be archived. */
export function hasPayments(invoice: Pick<Invoice, 'amount_paid'>): boolean {
  const paid = invoice.amount_paid
  return !!paid && /[1-9]/.test(paid)
}

export const DISPLAY_BADGE_LABELS: Record<NonNullable<Invoice['display_badge']>, string> = {
  paid: 'Paid',
  overdue: 'Overdue',
  partially_paid: 'Partially Paid',
  unpaid: 'Unpaid',
}

/** Today's date (YYYY-MM-DD) in an IANA timezone, e.g. the workspace's. */
export function todayInTimezone(timezone: string | undefined): string {
  try {
    return new Intl.DateTimeFormat('en-CA', {
      timeZone: timezone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(new Date())
  } catch {
    return new Intl.DateTimeFormat('en-CA').format(new Date())
  }
}

function dayNumber(iso: string): number {
  const [y, m, d] = iso.split('-').map(Number)
  return Date.UTC(y, m - 1, d) / 86_400_000
}

/**
 * Compact timing text for the list's Due cell: "Overdue 3d", "Due in 5d", "Due today".
 * The status itself (overdue / due soon / not due) comes from the server's status
 * engine; only the day count is computed here, against the workspace's "today".
 */
export function timingHint(
  invoice: Pick<Invoice, 'timing_status' | 'due_date'>,
  today: string,
): string | null {
  if (!invoice.due_date || !invoice.timing_status || invoice.timing_status === 'no_due_date')
    return null
  const diff = dayNumber(invoice.due_date) - dayNumber(today)
  if (invoice.timing_status === 'overdue') return `Overdue ${Math.max(1, -diff)}d`
  if (diff <= 0) return 'Due today'
  return `Due in ${diff}d`
}
