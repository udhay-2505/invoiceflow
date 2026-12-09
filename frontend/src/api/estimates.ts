import type {
  ApiPage,
  ApiSuccess,
  Estimate,
  EstimateListRow,
  EstimateStatus,
  PortalEstimate,
  SendResult,
} from '../types/api'
import { api } from './client'
import type { LineItemInput } from './invoices'

export interface EstimateListParams {
  status?: EstimateStatus
  party_id?: string
  search?: string
  date_from?: string
  date_to?: string
  page?: number
  page_size?: number
}

export interface EstimateInput {
  party_id: string | null
  /** Leave out on create to auto-generate (prefix + sequence). */
  estimate_number?: string
  estimate_date: string
  valid_until: string | null
  currency: string
  notes: string
  terms: string
  line_items: LineItemInput[]
}

export async function listEstimates(params: EstimateListParams): Promise<ApiPage<EstimateListRow>> {
  const { data } = await api.get<ApiPage<EstimateListRow>>('/estimates/', { params })
  return data
}

export async function getEstimate(id: string): Promise<Estimate> {
  const { data } = await api.get<ApiSuccess<Estimate>>(`/estimates/${id}/`)
  return data.data
}

export async function getNextEstimateNumber(): Promise<string> {
  const { data } = await api.get<ApiSuccess<{ estimate_number: string }>>('/estimates/next-number/')
  return data.data.estimate_number
}

export async function createEstimate(input: EstimateInput): Promise<Estimate> {
  const { data } = await api.post<ApiSuccess<Estimate>>('/estimates/', input)
  return data.data
}

export async function updateEstimate(id: string, input: Partial<EstimateInput>): Promise<Estimate> {
  const { data } = await api.put<ApiSuccess<Estimate>>(`/estimates/${id}/`, input)
  return data.data
}

export async function deleteEstimate(id: string): Promise<void> {
  await api.delete(`/estimates/${id}/`)
}

export async function markEstimateSent(id: string): Promise<{ share_url: string; estimate: Estimate }> {
  const { data } = await api.post<ApiSuccess<{ share_url: string; estimate: Estimate }>>(
    `/estimates/${id}/mark-sent/`,
  )
  return data.data
}

export async function markEstimate(id: string, outcome: 'accepted' | 'rejected'): Promise<Estimate> {
  const path = outcome === 'accepted' ? 'mark-accepted' : 'mark-rejected'
  const { data } = await api.post<ApiSuccess<Estimate>>(`/estimates/${id}/${path}/`)
  return data.data
}

export async function convertEstimate(id: string): Promise<{ invoice_id: string; invoice_number: string }> {
  const { data } = await api.post<ApiSuccess<{ invoice_id: string; invoice_number: string }>>(
    `/estimates/${id}/convert/`,
  )
  return data.data
}

/** Download the estimate PDF without leaving the page. */
export async function downloadEstimatePdf(id: string, number: string): Promise<void> {
  const response = await api.get<Blob>(`/estimates/${id}/pdf/`, { responseType: 'blob' })
  const href = URL.createObjectURL(response.data)
  try {
    const link = document.createElement('a')
    link.href = href
    link.download = `estimate-${number.replace(/[^A-Za-z0-9._-]+/g, '-')}.pdf`
    document.body.appendChild(link)
    link.click()
    link.remove()
  } finally {
    setTimeout(() => URL.revokeObjectURL(href), 1000)
  }
}

// --- public portal (no login) ---------------------------------------------------------

export async function getPortalEstimate(token: string): Promise<PortalEstimate> {
  const { data } = await api.get<ApiSuccess<PortalEstimate>>(`/estimate-portal/${encodeURIComponent(token)}/`)
  return data.data
}

export async function respondToEstimate(
  token: string,
  action: 'accept' | 'reject',
  message: string,
): Promise<EstimateStatus> {
  const { data } = await api.post<ApiSuccess<{ status: EstimateStatus }>>(
    `/estimate-portal/${encodeURIComponent(token)}/respond/`,
    { action, message },
  )
  return data.data.status
}

/** Email the estimate's portal link to the party (a draft becomes sent). */
export async function sendEstimateEmail(id: string): Promise<SendResult> {
  const { data } = await api.post<ApiSuccess<SendResult>>(`/estimates/${id}/send-email/`)
  return data.data
}
