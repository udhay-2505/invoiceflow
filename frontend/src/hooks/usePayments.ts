import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createPayment,
  deletePayment,
  listPayments,
  updatePayment,
  uploadReceipt,
  type PaymentInput,
} from '../api/payments'
import { INVOICES_KEY } from './useInvoices'

export const paymentsKey = (invoiceId: string) => ['payments', invoiceId] as const

/** After any payment change, balances and status badges must refresh everywhere. */
function useRefresh(invoiceId: string) {
  const queryClient = useQueryClient()
  return () =>
    Promise.all([
      queryClient.invalidateQueries({ queryKey: paymentsKey(invoiceId) }),
      queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'detail', invoiceId] }),
      queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'list'] }),
    ])
}

export function usePayments(invoiceId: string) {
  return useQuery({ queryKey: paymentsKey(invoiceId), queryFn: () => listPayments(invoiceId) })
}

export function useSavePayment(invoiceId: string, paymentId?: string) {
  const refresh = useRefresh(invoiceId)
  return useMutation({
    mutationFn: async ({ input, receipt }: { input: PaymentInput; receipt?: File | null }) => {
      const result = paymentId
        ? await updatePayment(paymentId, input)
        : await createPayment(invoiceId, input)
      if (receipt) await uploadReceipt(result.payment.id, receipt)
      return result
    },
    onSettled: refresh,
  })
}

export function useDeletePayment(invoiceId: string) {
  const refresh = useRefresh(invoiceId)
  return useMutation({ mutationFn: deletePayment, onSettled: refresh })
}
