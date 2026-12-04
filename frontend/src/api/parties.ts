import type { ApiPage, ApiSuccess, Party, PartyType } from '../types/api'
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
