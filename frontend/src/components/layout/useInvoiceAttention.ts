import { useInvoices } from '../../hooks/useInvoices'

/** Invoices needing attention: overdue, confirmed, not archived. Shares the invoice-list
 *  cache key, so any list invalidation (payments, confirm, archive…) refreshes it too. */
export function useInvoiceAttentionCount(): number {
  const { data } = useInvoices({ timing_status: 'overdue', page_size: 1 })
  return data?.meta.total ?? 0
}
