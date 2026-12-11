import type { ApiSuccess } from '../types/api'
import type { CashForecast, OpeningBalance, RecurringCashItem, RecurringCashItemInput } from '../types/reports'
import { api } from './client'

/** 400 `opening_balance_required` until an opening balance is set. */
export async function getCashForecast(): Promise<CashForecast> {
  const { data } = await api.get<ApiSuccess<CashForecast>>('/reports/cash-forecast/')
  return data.data
}

export async function runCashScenario(delayDays: number, invoiceIds: string[]): Promise<CashForecast> {
  const { data } = await api.post<ApiSuccess<CashForecast>>('/reports/cash-forecast/scenario/', {
    delay_days: delayDays,
    invoice_ids: invoiceIds,
  })
  return data.data
}

export async function getOpeningBalance(): Promise<OpeningBalance> {
  const { data } = await api.get<ApiSuccess<OpeningBalance>>('/workspace/opening-balance/')
  return data.data
}

export async function setOpeningBalance(balance: string, asOfDate: string): Promise<OpeningBalance> {
  const { data } = await api.post<ApiSuccess<OpeningBalance>>('/workspace/opening-balance/', {
    balance,
    as_of_date: asOfDate,
  })
  return data.data
}

export async function listRecurringItems(): Promise<RecurringCashItem[]> {
  const { data } = await api.get<ApiSuccess<RecurringCashItem[]>>('/workspace/recurring-items/', {
    params: { include_inactive: true },
  })
  return data.data
}

export async function createRecurringItem(input: RecurringCashItemInput): Promise<RecurringCashItem> {
  const { data } = await api.post<ApiSuccess<RecurringCashItem>>('/workspace/recurring-items/', input)
  return data.data
}

export async function updateRecurringItem(
  id: string,
  input: Partial<RecurringCashItemInput>,
): Promise<RecurringCashItem> {
  const { data } = await api.patch<ApiSuccess<RecurringCashItem>>(`/workspace/recurring-items/${id}/`, input)
  return data.data
}

export async function deleteRecurringItem(id: string): Promise<void> {
  await api.delete(`/workspace/recurring-items/${id}/`)
}
