import type { Invoice } from '../../types/api'

/** Whether the in-app "Collect payment" applies: a confirmed, active INR receivable with
 *  something still due. The same rules the server applies (apps/payments/online.py). */
export function canCollectOnline(invoice: Invoice): boolean {
  return (
    invoice.review_status === 'confirmed' &&
    !invoice.is_archived &&
    invoice.direction === 'incoming' &&
    invoice.currency === 'INR' &&
    invoice.payment_status !== null &&
    invoice.payment_status !== 'paid'
  )
}
