import type { HealthResponse } from '../types/api'
import { api } from './client'

export async function getHealth(): Promise<HealthResponse> {
  const { data } = await api.get<HealthResponse>('/health/')
  return data
}
