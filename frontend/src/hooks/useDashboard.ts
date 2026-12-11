import { keepPreviousData, useQuery } from '@tanstack/react-query'
import {
  getActivityChart,
  getDashboardSummary,
  getDeadlineAlerts,
  getRecentPayments,
} from '../api/dashboard'
import { getDashboardKpis } from '../api/reports'
import type { ChartView } from '../types/api'
import type { DashboardPeriod } from '../types/reports'
import { INVOICES_KEY } from './useInvoices'

// Default staleTime (0) means the dashboard refetches each time it is opened, so it
// reflects payments, confirmations and archives made elsewhere in the app.
export const DASHBOARD_KEY = ['dashboard'] as const

export function useDashboardSummary() {
  return useQuery({ queryKey: [...DASHBOARD_KEY, 'summary'], queryFn: getDashboardSummary })
}

export function useActivityChart(view: ChartView, period: number) {
  return useQuery({
    queryKey: [...DASHBOARD_KEY, 'chart', view, period],
    queryFn: () => getActivityChart(view, period),
    placeholderData: keepPreviousData,
  })
}

/** Lives under the invoices key so invoice/payment cache invalidations refresh it too. */
export function useDeadlineAlerts() {
  return useQuery({ queryKey: [...INVOICES_KEY, 'list', 'alerts'], queryFn: getDeadlineAlerts })
}

export function useRecentPayments() {
  return useQuery({ queryKey: [...DASHBOARD_KEY, 'recent-payments'], queryFn: () => getRecentPayments(5) })
}

/** Phase 17A KPI tiles and alerts (GET /api/dashboard/?period=…). One cache entry per
 * period; switching to a period not loaded yet shows the loading state. */
export function useDashboardKpis(period: DashboardPeriod) {
  return useQuery({ queryKey: [...DASHBOARD_KEY, 'kpis', period], queryFn: () => getDashboardKpis(period) })
}
