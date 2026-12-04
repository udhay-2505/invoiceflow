import type {
  ApiPage,
  ApiSuccess,
  ConfirmedInvoice,
  Invoice,
  InvoiceDirection,
  UploadResult,
} from '../types/api'
import { api } from './client'

export interface InvoiceListParams {
  direction?: InvoiceDirection
  party_id?: string
  search?: string
  sort?: string
  page?: number
  page_size?: number
}

/** Fields editable during review. Amounts are decimal strings; '' / null clears. */
export interface InvoiceInput {
  party_id: string | null
  direction: InvoiceDirection
  invoice_number: string
  invoice_date: string | null
  due_date: string | null
  currency: string
  description: string
  subtotal: string
  discount: string
  tax_amount: string
  total: string
}

export async function listInvoices(params: InvoiceListParams): Promise<ApiPage<Invoice>> {
  const { data } = await api.get<ApiPage<Invoice>>('/invoices/', { params })
  return data
}

export async function getInvoice(id: string): Promise<Invoice> {
  const { data } = await api.get<ApiSuccess<Invoice>>(`/invoices/${id}/`)
  return data.data
}

export async function updateInvoice(id: string, input: Partial<InvoiceInput>): Promise<Invoice> {
  const { data } = await api.put<ApiSuccess<Invoice>>(`/invoices/${id}/`, input)
  return data.data
}

export async function confirmInvoice(id: string): Promise<ConfirmedInvoice> {
  const { data } = await api.post<ApiSuccess<ConfirmedInvoice>>(`/invoices/${id}/confirm/`)
  return data.data
}

/** Only pending-review invoices can be deleted (the server returns 409 otherwise). */
export async function deleteInvoice(id: string): Promise<void> {
  await api.delete(`/invoices/${id}/`)
}

export async function uploadDocument(
  file: File,
  direction: InvoiceDirection,
  onProgress?: (fraction: number) => void,
): Promise<UploadResult> {
  const form = new FormData()
  form.append('file', file)
  form.append('direction', direction)
  const { data } = await api.post<ApiSuccess<UploadResult>>('/documents/upload/', form, {
    onUploadProgress: (event) => {
      if (onProgress && event.total) onProgress(event.loaded / event.total)
    },
  })
  return data.data
}
