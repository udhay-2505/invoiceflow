import type { ApiSuccess } from '../types/api'
import type { ClientRankings, HealthScoreResponse, PartyFinancialProfile } from '../types/reports'
import { api } from './client'

export async function getHealthScore(): Promise<HealthScoreResponse> {
  const { data } = await api.get<ApiSuccess<HealthScoreResponse>>('/reports/health-score/')
  return data.data
}

export async function getClientRankings(): Promise<ClientRankings> {
  const { data } = await api.get<ApiSuccess<ClientRankings>>('/reports/client-rankings/')
  return data.data
}

export async function getPartyFinancialProfile(partyId: string): Promise<PartyFinancialProfile> {
  const { data } = await api.get<ApiSuccess<PartyFinancialProfile>>(`/parties/${partyId}/financial-profile/`)
  return data.data
}
