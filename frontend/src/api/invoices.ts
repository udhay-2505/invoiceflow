import axios from 'axios'
import type {
  EmailLogEntry,
  PortalInvoice,
  CheckoutVerification,
  RazorpayOrderDetails,
  RazorpayPaymentResponse,
  SendResult,
  ApiPage,
  ApiSuccess,
  ConfirmedInvoice,
  ExtractionResponse,
  Invoice,
  InvoiceDirection,
  ShippingDetails,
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

/** One line as sent to the server: no totals (the server computes them). */
export interface LineItemInput {
  item_id: string | null
  description: string
  quantity: string
  unit_price: string
  tax_rate_bps: number
  discount_bps: number
  /** Ignored for estimates. */
  hsn_sac_code?: string
  tax_type?: 'igst' | 'cgst_sgst'
}

export interface ManualInvoiceInput {
  direction: InvoiceDirection
  party_id: string
  /** Leave out to auto-generate (prefix + sequence). */
  invoice_number?: string
  invoice_date: string
  due_date: string | null
  currency: string
  notes: string
  line_items: LineItemInput[]
  /** Present -> a shipping invoice. */
  shipping_details?: ShippingDetailsInput
}

/** Everything but the derived fields (financial_year, roundoff_amount). */
export type ShippingDetailsInput = Partial<Omit<ShippingDetails, 'financial_year' | 'roundoff_amount'>>

/** Create or replace the shipping details (makes it a shipping invoice). */
export async function saveShippingDetails(id: string, details: ShippingDetailsInput): Promise<Invoice> {
  const { data } = await api.put<ApiSuccess<Invoice>>(`/invoices/${id}/shipping/`, details)
  return data.data
}

/** Back to a standard invoice. */
export async function removeShippingDetails(id: string): Promise<Invoice> {
  const { data } = await api.delete<ApiSuccess<Invoice>>(`/invoices/${id}/shipping/`)
  return data.data
}

export async function createManualInvoice(input: ManualInvoiceInput): Promise<ConfirmedInvoice> {
  const { data } = await api.post<ApiSuccess<ConfirmedInvoice>>('/invoices/manual/', input)
  return data.data
}

/** The number the next auto-numbered invoice would get (not reserved). */
export async function getNextInvoiceNumber(direction: InvoiceDirection): Promise<string> {
  const { data } = await api.get<ApiSuccess<{ invoice_number: string }>>('/invoices/next-number/', {
    params: { direction },
  })
  return data.data.invoice_number
}

export async function replaceLineItems(
  id: string,
  lineItems: LineItemInput[],
  isOverpaymentConfirmed = false,
): Promise<Invoice> {
  const { data } = await api.put<ApiSuccess<Invoice>>(`/invoices/${id}/line-items/`, {
    line_items: lineItems,
    is_overpayment_confirmed: isOverpaymentConfirmed,
  })
  return data.data
}

/** Email the invoice (with its portal link) to the party. */
export async function sendInvoice(id: string): Promise<SendResult> {
  const { data } = await api.post<ApiSuccess<SendResult>>(`/invoices/${id}/send/`)
  return data.data
}

export async function getInvoiceEmailLog(id: string): Promise<EmailLogEntry[]> {
  const { data } = await api.get<ApiSuccess<EmailLogEntry[]>>(`/invoices/${id}/email-log/`)
  return data.data
}

/** Public invoice portal (no login). */
export async function getPortalInvoice(token: string): Promise<PortalInvoice> {
  const { data } = await api.get<ApiSuccess<PortalInvoice>>(`/invoice-portal/${encodeURIComponent(token)}/`)
  return data.data
}

// --- online payments (Phase 14) -----------------------------------------------------------

/** Create (or reuse) a Razorpay order for the invoice's balance, from the public portal. */
export async function createPortalRazorpayOrder(token: string): Promise<RazorpayOrderDetails> {
  const { data } = await api.post<ApiSuccess<RazorpayOrderDetails>>(
    `/invoice-portal/${encodeURIComponent(token)}/razorpay-order/`,
  )
  return data.data
}

/** Checkout's success callback: the server checks the signature, confirms the payment with
 *  Razorpay and records it (or leaves it to the webhook if not captured yet). */
export async function verifyPortalPayment(
  token: string,
  body: RazorpayPaymentResponse,
): Promise<CheckoutVerification> {
  const { data } = await api.post<ApiSuccess<CheckoutVerification>>(
    `/invoice-portal/${encodeURIComponent(token)}/payment-callback/`,
    body,
  )
  return data.data
}

/** In-app "Collect payment": a Razorpay order for the invoice's balance (owner/admin). */
export async function createInvoiceRazorpayOrder(id: string): Promise<RazorpayOrderDetails> {
  const { data } = await api.post<ApiSuccess<RazorpayOrderDetails>>(`/invoices/${id}/razorpay-order/`)
  return data.data
}

/** In-app Checkout callback; same checks and recording as the portal's. */
export async function verifyInvoicePayment(
  id: string,
  body: RazorpayPaymentResponse,
): Promise<CheckoutVerification> {
  const { data } = await api.post<ApiSuccess<CheckoutVerification>>(`/invoices/${id}/razorpay-verify/`, body)
  return data.data
}
