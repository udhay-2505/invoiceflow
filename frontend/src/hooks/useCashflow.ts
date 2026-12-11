import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import {
  createRecurringItem,
  deleteRecurringItem,
  getCashForecast,
  getOpeningBalance,
  listRecurringItems,
  runCashScenario,
  setOpeningBalance,
  updateRecurringItem,
} from '../api/cashflow'
import type { RecurringCashItemInput } from '../types/reports'

export const CASHFLOW_KEY = ['cashflow'] as const

/** True for the forecast's "set your opening balance first" answer. */
export function isOpeningBalanceRequired(error: unknown): boolean {
  return axios.isAxiosError(error) && error.response?.data?.error?.code === 'opening_balance_required'
}

export function useCashForecast() {
  return useQuery({
    queryKey: [...CASHFLOW_KEY, 'forecast'],
    queryFn: getCashForecast,
    retry: (count, error) => !isOpeningBalanceRequired(error) && count < 2,
  })
}

export function useCashScenario() {
  return useMutation({
    mutationFn: ({ delayDays, invoiceIds }: { delayDays: number; invoiceIds: string[] }) =>
      runCashScenario(delayDays, invoiceIds),
  })
}

export function useOpeningBalance() {
  return useQuery({ queryKey: [...CASHFLOW_KEY, 'opening-balance'], queryFn: getOpeningBalance })
}

/** Anything that changes the forecast's inputs refreshes every cash flow query. */
function useCashflowRefresh() {
  const queryClient = useQueryClient()
  return () => queryClient.invalidateQueries({ queryKey: CASHFLOW_KEY })
}

export function useSetOpeningBalance() {
  const refresh = useCashflowRefresh()
  return useMutation({
    mutationFn: ({ balance, asOfDate }: { balance: string; asOfDate: string }) => setOpeningBalance(balance, asOfDate),
    onSuccess: refresh,
  })
}

export function useRecurringItems() {
  return useQuery({ queryKey: [...CASHFLOW_KEY, 'recurring-items'], queryFn: listRecurringItems })
}

export function useSaveRecurringItem(id?: string) {
  const refresh = useCashflowRefresh()
  return useMutation({
    mutationFn: (input: RecurringCashItemInput) => (id ? updateRecurringItem(id, input) : createRecurringItem(input)),
    onSuccess: refresh,
  })
}

export function useToggleRecurringItem() {
  const refresh = useCashflowRefresh()
  return useMutation({
    mutationFn: ({ id, isActive }: { id: string; isActive: boolean }) => updateRecurringItem(id, { is_active: isActive }),
    onSuccess: refresh,
  })
}

export function useDeleteRecurringItem() {
  const refresh = useCashflowRefresh()
  return useMutation({ mutationFn: deleteRecurringItem, onSuccess: refresh })
}
