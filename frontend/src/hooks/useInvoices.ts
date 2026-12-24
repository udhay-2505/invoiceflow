import type { InvoiceDirection } from '../types/api'
import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  archiveInvoice,
  confirmInvoice,
  deleteInvoice,
  extractInvoice,
  getExtraction,
  getInvoice,
  listInvoices,
  unarchiveInvoice,
  updateInvoice,
  type InvoiceInput,
  type InvoiceListParams,
  createManualInvoice,
  getNextInvoiceNumber,
  replaceLineItems,
  removeShippingDetails,
  saveShippingDetails,
  type LineItemInput,
  type ShippingDetailsInput,
  type ManualInvoiceInput,
  getInvoiceEmailLog,
  getPortalInvoice,
  sendInvoice,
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

export function useExtraction(id: string | undefined, enabled = true) {
  return useQuery({
    queryKey: [...INVOICES_KEY, 'extraction', id],
    queryFn: () => getExtraction(id!),
    enabled: !!id && enabled,
    retry: false,
  })
}

/** POST /extract/: updates both the invoice and its extraction in the cache. */
export function useExtractInvoice(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => extractInvoice(id),
    onSuccess: (result) => {
      queryClient.setQueryData([...INVOICES_KEY, 'detail', id], result.invoice)
      queryClient.setQueryData([...INVOICES_KEY, 'extraction', id], result)
    },
  })
}

/** Archive (true) or unarchive (false) a confirmed invoice. */
export function useSetInvoiceArchived() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ id, archived }: { id: string; archived: boolean }) =>
      archived ? archiveInvoice(id) : unarchiveInvoice(id),
    onSuccess: (invoice) => {
      queryClient.setQueryData([...INVOICES_KEY, 'detail', invoice.id], invoice)
      queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'list'] })
    },
  })
}

/** Create a confirmed invoice from line items (Phase 9). */
export function useCreateManualInvoice() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: ManualInvoiceInput) => createManualInvoice(input),
    onSuccess: (invoice) => {
      queryClient.setQueryData([...INVOICES_KEY, 'detail', invoice.id], invoice)
      queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'list'] })
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    },
  })
}

/** Preview of the next auto-generated number for a direction (nothing is reserved). */
export function useNextInvoiceNumber(direction: InvoiceDirection) {
  return useQuery({
    queryKey: [...INVOICES_KEY, 'next-number', direction],
    queryFn: () => getNextInvoiceNumber(direction),
    staleTime: 0,
  })
}

export function useReplaceLineItems(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ lines, confirmed }: { lines: LineItemInput[]; confirmed?: boolean }) =>
      replaceLineItems(id, lines, confirmed),
    onSuccess: (invoice) => {
      queryClient.setQueryData([...INVOICES_KEY, 'detail', id], invoice)
      queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'list'] })
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    },
  })
}

/** PUT (save) or DELETE (remove) an invoice's shipping details; both change its total. */
export function useShippingDetails(id: string) {
  const queryClient = useQueryClient()
  const onSuccess = (invoice: Awaited<ReturnType<typeof saveShippingDetails>>) => {
    queryClient.setQueryData([...INVOICES_KEY, 'detail', id], invoice)
    queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'list'] })
    queryClient.invalidateQueries({ queryKey: ['dashboard'] })
  }
  return {
    save: useMutation({ mutationFn: (details: ShippingDetailsInput) => saveShippingDetails(id, details), onSuccess }),
    remove: useMutation({ mutationFn: () => removeShippingDetails(id), onSuccess }),
  }
}

export function useInvoiceEmailLog(id: string | undefined) {
  return useQuery({
    queryKey: [...INVOICES_KEY, 'email-log', id],
    queryFn: () => getInvoiceEmailLog(id!),
    enabled: !!id,
  })
}

export function useSendInvoice(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: () => sendInvoice(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'detail', id] })
      queryClient.invalidateQueries({ queryKey: [...INVOICES_KEY, 'email-log', id] })
    },
  })
}

export function usePortalInvoice(token: string | undefined) {
  return useQuery({
    queryKey: ['invoice-portal', token],
    queryFn: () => getPortalInvoice(token!),
    enabled: !!token,
    retry: false,
  })
}
