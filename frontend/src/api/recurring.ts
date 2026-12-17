import type {
  ApiPage,
  ApiSuccess,
  InvoiceDirection,
  PendingGeneratedInvoice,
  RecurringFrequency,
  RecurringInvoice,
  RecurringInvoiceListRow,
  RecurringStatus,
} from '../types/api'
import { api } from './client'
import type { LineItemInput } from './invoices'

export interface RecurringListParams {
  status?: RecurringStatus
  page?: number
  page_size?: number
}

/** next_date is never sent: the server schedules it from start_date and frequency. */
export interface RecurringInvoiceInput {
  party_id: string
  direction: InvoiceDirection
  frequency: RecurringFrequency
  start_date: string
  end_date: string | null
  description: string
  currency: string
  line_items: LineItemInput[]
}

export async function listRecurringInvoices(
  params: RecurringListParams,
): Promise<ApiPage<RecurringInvoiceListRow>> {
  const { data } = await api.get<ApiPage<RecurringInvoiceListRow>>('/recurring-invoices/', { params })
  return data
}

export async function getRecurringInvoice(id: string): Promise<RecurringInvoice> {
  const { data } = await api.get<ApiSuccess<RecurringInvoice>>(`/recurring-invoices/${id}/`)
  return data.data
}

export async function createRecurringInvoice(input: RecurringInvoiceInput): Promise<RecurringInvoice> {
  const { data } = await api.post<ApiSuccess<RecurringInvoice>>('/recurring-invoices/', input)
  return data.data
}

export async function updateRecurringInvoice(
  id: string,
  input: Partial<RecurringInvoiceInput> & { is_active?: boolean },
): Promise<RecurringInvoice> {
  const { data } = await api.patch<ApiSuccess<RecurringInvoice>>(`/recurring-invoices/${id}/`, input)
  return data.data
}

export async function deleteRecurringInvoice(id: string): Promise<void> {
  await api.delete(`/recurring-invoices/${id}/`)
}

export async function listPendingGeneratedInvoices(): Promise<PendingGeneratedInvoice[]> {
  const { data } = await api.get<ApiSuccess<PendingGeneratedInvoice[]>>(
    '/recurring-invoices/pending-invoices/',
  )
  return data.data
}
