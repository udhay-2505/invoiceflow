import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { getReport, type ReportParams } from '../api/reports'
import type { ReportSlug } from '../types/reports'

// Under the dashboard key's sibling: reports refetch whenever they're opened (staleTime 0).
export const REPORTS_KEY = ['reports'] as const

export function useReport<T>(slug: ReportSlug, params: ReportParams, enabled = true) {
  return useQuery({
    queryKey: [...REPORTS_KEY, slug, params],
    queryFn: () => getReport<T>(slug, params),
    placeholderData: keepPreviousData,
    enabled,
  })
}
