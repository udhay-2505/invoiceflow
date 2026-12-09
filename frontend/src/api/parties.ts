import type { ApiPage, ApiSuccess, ClientPortal, Party, PartyType } from '../types/api'
import { api } from './client'

export interface PartyListParams {
  type?: PartyType
  custom_type?: string
  is_archived?: boolean
  search?: string
  page?: number
  page_size?: number
}

export interface PartyInput {
  type: PartyType
  /** Required when type is 'other'; ignored (stored empty) otherwise. */
  custom_type: string
  display_name: string
  company_name: string
  contact_person: string
  email: string
  phone: string
  billing_address: string
  gstin: string
  bank_account_number: string
  notes: string
  is_archived?: boolean
  reminder_opt_out?: boolean
  custom_values: { definition_id: string; value_text: string }[]
}

export async function listParties(params: PartyListParams): Promise<ApiPage<Party>> {
  const { data } = await api.get<ApiPage<Party>>('/parties/', { params })
  return data
}

/** Custom party types already used in this workspace (for suggestions and filtering). */
export async function listCustomTypes(): Promise<string[]> {
  const { data } = await api.get<ApiSuccess<string[]>>('/parties/custom-types/')
  return data.data
}

export async function getParty(id: string): Promise<Party> {
  const { data } = await api.get<ApiSuccess<Party>>(`/parties/${id}/`)
  return data.data
}

export async function createParty(input: PartyInput): Promise<Party> {
  const { data } = await api.post<ApiSuccess<Party>>('/parties/', input)
  return data.data
}

export async function updateParty(id: string, input: Partial<PartyInput>): Promise<Party> {
  const { data } = await api.put<ApiSuccess<Party>>(`/parties/${id}/`, input)
  return data.data
}

/** Archives by default; `hard` deletes permanently. */
export async function deleteParty(id: string, hard = false): Promise<void> {
  await api.delete(`/parties/${id}/`, { params: hard ? { hard: true } : undefined })
}

/** Issue (or replace) the party's client portal link. */
export async function generatePortalLink(partyId: string): Promise<{ portal_url: string; created_at: string }> {
  const { data } = await api.post<ApiSuccess<{ portal_url: string; created_at: string }>>(
    '/workspace/client-portal/generate/',
    { party_id: partyId },
  )
  return data.data
}

export async function revokePortalLink(partyId: string): Promise<void> {
  await api.delete(`/workspace/client-portal/${partyId}/`)
}

// --- public (no login) ----------------------------------------------------------------

export async function getClientPortal(token: string): Promise<ClientPortal> {
  const { data } = await api.get<ApiSuccess<ClientPortal>>(`/client-portal/${encodeURIComponent(token)}/`)
  return data.data
}

export interface UnsubscribeResult {
  message: string
  workspace_name: string
  workspace_email: string | null
}

export async function unsubscribe(token: string): Promise<UnsubscribeResult> {
  const { data } = await api.get<ApiSuccess<UnsubscribeResult>>(`/unsubscribe/${encodeURIComponent(token)}/`)
  return data.data
}
