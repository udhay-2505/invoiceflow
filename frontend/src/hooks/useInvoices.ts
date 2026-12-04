import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  confirmInvoice,
  deleteInvoice,
  getInvoice,
  listInvoices,
  updateInvoice,
  type InvoiceInput,
  type InvoiceListParams,
} from '../api/invoices'

export const INVOICES_KEY = ['invoices'] as const

export function useInvoices(params: InvoiceListParams) {
  return useQuery({
    queryKey: [...INVOICES_KEY, 'list', params],
    queryFn: () => listInvoices(params),
    placeholderData: keepPreviousData,
  })
}

export function useInvoice(id: string | undefined) {
  return useQuery({
    queryKey: [...INVOICES_KEY, 'detail', id],
    queryFn: () => getInvoice(id!),
    enabled: !!id,
  })
}

export function useUpdateInvoice(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: Partial<InvoiceInput>) => updateInvoice(id, input),
    onSuccess: (invoice) => {
      queryClient.setQueryData([...INVOICES_KEY, 'detail', id], invoice)
      queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'list'] })
    },
  })
}

export function useConfirmInvoice(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => confirmInvoice(id),
    onSuccess: (invoice) => {
      queryClient.setQueryData([...INVOICES_KEY, 'detail', id], invoice)
      queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'list'] })
    },
  })
}

export function useDeleteInvoice() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: deleteInvoice,
    onSuccess: (_data, id) => {
      queryClient.removeQueries({ queryKey: [...INVOICES_KEY, 'detail', id] })
      queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'list'] })
    },
  })
}
