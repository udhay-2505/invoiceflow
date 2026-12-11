import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import { dismissAlert, dismissAllAlerts, generateAlerts, listAlerts } from '../api/alerts'
import type { AlertSeverity, BusinessAlert, DashboardKpis } from '../types/reports'
import { DASHBOARD_KEY } from './useDashboard'

export const ALERTS_KEY = ['alerts'] as const
const KPIS_KEY = [...DASHBOARD_KEY, 'kpis']

export function useAlerts(severity?: AlertSeverity) {
  return useQuery({ queryKey: [...ALERTS_KEY, severity ?? 'all'], queryFn: () => listAlerts(severity) })
}

function refresh(qc: QueryClient) {
  return Promise.all([
    qc.invalidateQueries({ queryKey: ALERTS_KEY }),
    qc.invalidateQueries({ queryKey: KPIS_KEY }),
  ])
}

/** Dismiss one alert. Optimistic: it disappears from every alert list and the dashboard
 * at once, and comes back if the request fails. */
export function useDismissAlert() {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: dismissAlert,
    onMutate: async (id: string) => {
      await Promise.all([qc.cancelQueries({ queryKey: ALERTS_KEY }), qc.cancelQueries({ queryKey: KPIS_KEY })])
      const lists = qc.getQueriesData<BusinessAlert[]>({ queryKey: ALERTS_KEY })
      const kpis = qc.getQueryData<DashboardKpis>(KPIS_KEY)
      for (const [key, list] of lists) {
        if (list) qc.setQueryData(key, list.filter((a) => a.id !== id))
      }
      if (kpis) qc.setQueryData(KPIS_KEY, { ...kpis, alerts: kpis.alerts.filter((a) => a.id !== id) })
      return { lists, kpis }
    },
    onError: (_error, _id, context) => {
      for (const [key, list] of context?.lists ?? []) qc.setQueryData(key, list)
      if (context?.kpis) qc.setQueryData(KPIS_KEY, context.kpis)
    },
    onSettled: () => refresh(qc),
  })
}

export function useDismissAllAlerts() {
  const qc = useQueryClient()
  return useMutation({ mutationFn: dismissAllAlerts, onSettled: () => refresh(qc) })
}

export function useGenerateAlerts() {
  const qc = useQueryClient()
  return useMutation({ mutationFn: generateAlerts, onSettled: () => refresh(qc) })
}
