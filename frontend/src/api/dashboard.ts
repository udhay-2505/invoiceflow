import type {
  ActivityChart,
  ApiSuccess,
  ChartView,
  DashboardSummary,
  DeadlineAlert,
  RecentPayment,
} from '../types/api'
import { api } from './client'

export async function getDashboardSummary(): Promise<DashboardSummary> {
  const { data } = await api.get<ApiSuccess<DashboardSummary>>('/dashboard/summary/')
  return data.data
}

export async function getActivityChart(view: ChartView, period: number): Promise<ActivityChart> {
  const { data } = await api.get<ApiSuccess<ActivityChart>>('/dashboard/chart/', {
    params: { view, period },
  })
  return data.data
}

/** Overdue and due-soon invoices, most urgent first (max 20). */
export async function getDeadlineAlerts(): Promise<DeadlineAlert[]> {
  const { data } = await api.get<ApiSuccess<DeadlineAlert[]>>('/invoices/alerts/')
  return data.data
}

export async function getRecentPayments(pageSize = 5): Promise<RecentPayment[]> {
  const { data } = await api.get<ApiSuccess<RecentPayment[]>>('/payments/', {
    params: { page_size: pageSize },
  })
  return data.data
}
