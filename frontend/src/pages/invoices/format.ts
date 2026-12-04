import type { Invoice, InvoiceDirection, PaymentStatus, TimingStatus } from '../../types/api'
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
