import axios from 'axios'
import type {
  ApiSuccess,
  Balance,
  InvoiceDocument,
  PaymentList,
  PaymentMethod,
  PaymentResult,
} from '../types/api'
import { api } from './client'

export interface PaymentInput {
  amount: string
  payment_date: string
  method: PaymentMethod
  reference: string
  notes: string
  /** Create only: same key on retry; a new key when re-submitting after confirmation. */
  idempotency_key?: string
  is_overpayment_confirmed?: boolean
}

export async function listPayments(invoiceId: string): Promise<PaymentList> {
  const { data } = await api.get<ApiSuccess<PaymentList>>(`/invoices/${invoiceId}/payments/`)
  return data.data
}

export async function createPayment(invoiceId: string, input: PaymentInput): Promise<PaymentResult> {
  const { data } = await api.post<ApiSuccess<PaymentResult>>(`/invoices/${invoiceId}/payments/`, input)
  return data.data
}

export async function updatePayment(
  paymentId: string,
  input: Omit<PaymentInput, 'idempotency_key'>,
): Promise<PaymentResult> {
  const { data } = await api.put<ApiSuccess<PaymentResult>>(`/payments/${paymentId}/`, input)
  return data.data
}

export async function deletePayment(paymentId: string): Promise<{ id: string; balance: Balance }> {
  const { data } = await api.delete<ApiSuccess<{ id: string; balance: Balance }>>(
    `/payments/${paymentId}/`,
  )
  return data.data
}

export async function uploadReceipt(paymentId: string, file: File): Promise<InvoiceDocument> {
  const form = new FormData()
  form.append('file', file)
  const { data } = await api.post<ApiSuccess<InvoiceDocument>>(`/payments/${paymentId}/documents/`, form)
  return data.data
}

/** The excess (decimal string) when the server asks to confirm an overpayment, else null. */
export function overpaymentFrom(error: unknown): string | null {
  if (!axios.isAxiosError(error) || error.response?.status !== 409) return null
  const body = error.response.data as { requires_overpayment_confirmation?: boolean; overpaid_by?: string }
  return body?.requires_overpayment_confirmation ? (body.overpaid_by ?? '') : null
}
