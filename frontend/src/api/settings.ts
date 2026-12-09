import type { ApiPage, ApiSuccess, TaxRate, WorkspaceSettings } from '../types/api'
import { api } from './client'

export type SettingsInput = Partial<Omit<WorkspaceSettings, 'id' | 'logo_url'>>

export async function getSettings(): Promise<WorkspaceSettings> {
  const { data } = await api.get<ApiSuccess<WorkspaceSettings>>('/workspace/settings/')
  return data.data
}

export async function updateSettings(input: SettingsInput): Promise<WorkspaceSettings> {
  const { data } = await api.put<ApiSuccess<WorkspaceSettings>>('/workspace/settings/', input)
  return data.data
}

export async function uploadLogo(file: File): Promise<string> {
  const form = new FormData()
  form.append('logo', file)
  const { data } = await api.post<ApiSuccess<{ logo_url: string }>>('/workspace/logo/', form)
  return data.data.logo_url
}

export async function deleteLogo(): Promise<void> {
  await api.delete('/workspace/logo/')
}

export async function listTaxRates(includeInactive = false): Promise<TaxRate[]> {
  const { data } = await api.get<ApiPage<TaxRate>>('/workspace/tax-rates/', {
    params: { page_size: 100, ...(includeInactive ? { include_inactive: true } : {}) },
  })
  return data.data
}

export interface TaxRateInput {
  name: string
  rate_bps: number
  is_default?: boolean
  is_active?: boolean
}

export async function createTaxRate(input: TaxRateInput): Promise<TaxRate> {
  const { data } = await api.post<ApiSuccess<TaxRate>>('/workspace/tax-rates/', input)
  return data.data
}

export async function updateTaxRate(id: string, input: Partial<TaxRateInput>): Promise<TaxRate> {
  const { data } = await api.put<ApiSuccess<TaxRate>>(`/workspace/tax-rates/${id}/`, input)
  return data.data
}

/** Soft delete (deactivate). The default rate can't be removed (409). */
export async function deleteTaxRate(id: string): Promise<void> {
  await api.delete(`/workspace/tax-rates/${id}/`)
}
