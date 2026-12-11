import type { ApiSuccess } from '../types/api'
import type { AlertSeverity, BusinessAlert } from '../types/reports'
import { api } from './client'

export async function listAlerts(severity?: AlertSeverity): Promise<BusinessAlert[]> {
  const { data } = await api.get<ApiSuccess<BusinessAlert[]>>('/alerts/', { params: { severity } })
  return data.data
}

export async function dismissAlert(id: string): Promise<BusinessAlert> {
  const { data } = await api.post<ApiSuccess<BusinessAlert>>(`/alerts/${id}/dismiss/`)
  return data.data
}

export async function dismissAllAlerts(filter: { severity: AlertSeverity } | { alert_type: string }): Promise<number> {
  const { data } = await api.post<ApiSuccess<{ dismissed: number }>>('/alerts/dismiss-all/', filter)
  return data.data.dismissed
}

export interface GenerateResult {
  created: number
  skipped: number
  resolved: number
  types_generated: string[]
}

export async function generateAlerts(): Promise<GenerateResult> {
  const { data } = await api.post<ApiSuccess<GenerateResult>>('/alerts/generate/')
  return data.data
}
