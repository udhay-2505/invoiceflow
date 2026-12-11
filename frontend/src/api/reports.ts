import type { ApiSuccess } from '../types/api'
import type { DashboardKpis, DashboardPeriod, ReportSlug } from '../types/reports'
import { api } from './client'
import { download } from './exports'

export type ReportParams = Record<string, string | number | undefined>

export async function getReport<T>(slug: ReportSlug, params: ReportParams): Promise<T> {
  const { data } = await api.get<ApiSuccess<T>>(`/reports/${slug}/`, { params })
  return data.data
}

/** CSV or PDF of a report, with the same params as the on-screen view. */
export function exportReport(slug: ReportSlug, format: 'csv' | 'pdf', params: ReportParams) {
  return download(`/reports/${slug}/export/`, { ...params, format }, `${slug}.${format}`)
}

export async function getDashboardKpis(period: DashboardPeriod = 'monthly'): Promise<DashboardKpis> {
  const { data } = await api.get<ApiSuccess<DashboardKpis>>('/dashboard/', { params: { period } })
  return data.data
}
