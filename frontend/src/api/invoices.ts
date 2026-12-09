import axios from 'axios'
import type {
  ApiPage,
  ApiSuccess,
  ConfirmedInvoice,
  ExtractionResponse,
  Invoice,
  InvoiceDirection,
  UploadResult,
} from '../types/api'
import { api } from './client'

export interface InvoiceListParams {
  /** true: archived invoices only; default: active (non-archived) only. */
  archived?: boolean
  direction?: InvoiceDirection
  payment_status?: 'unpaid' | 'partially_paid' | 'paid'
  timing_status?: 'overdue' | 'due_soon' | 'not_due' | 'no_due_date'
  /** invoice_date range, inclusive, YYYY-MM-DD */
  date_from?: string
  date_to?: string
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
  /** Request flag only: accept a new total below the amount already paid. */
  is_overpayment_confirmed?: boolean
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

export async function archiveInvoice(id: string): Promise<Invoice> {
  const { data } = await api.post<ApiSuccess<Invoice>>(`/invoices/${id}/archive/`)
  return data.data
}

export async function unarchiveInvoice(id: string): Promise<Invoice> {
  const { data } = await api.post<ApiSuccess<Invoice>>(`/invoices/${id}/unarchive/`)
  return data.data
}

/** Pending invoices, and confirmed/archived ones without payments (409 otherwise). */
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

/** Run AI extraction and pre-fill the invoice (pending review only). */
export async function extractInvoice(id: string): Promise<ExtractionResponse> {
  const { data } = await api.post<ApiSuccess<ExtractionResponse>>(`/invoices/${id}/extract/`)
  return data.data
}

/** The saved extraction, or null if this invoice hasn't been extracted yet. */
export async function getExtraction(id: string): Promise<ExtractionResponse | null> {
  try {
    const { data } = await api.get<ApiSuccess<ExtractionResponse>>(`/invoices/${id}/extraction/`)
    return data.data
  } catch (error) {
    if (axios.isAxiosError(error) && error.response?.status === 404) return null
    throw error
  }
}

export interface InvoiceOverpayment {
  totalPaidPaise: number
  newTotalPaise: number
}

/** The details of a 409 "new total is below the amount paid" response, or null. */
export function invoiceOverpaymentFrom(error: unknown): InvoiceOverpayment | null {
  if (!axios.isAxiosError(error) || error.response?.status !== 409) return null
  const body = error.response.data as {
    error?: { code?: string }
    total_paid_paise?: number
    new_total_paise?: number
  }
  if (body?.error?.code !== 'overpayment_would_result') return null
  return { totalPaidPaise: body.total_paid_paise ?? 0, newTotalPaise: body.new_total_paise ?? 0 }
}
