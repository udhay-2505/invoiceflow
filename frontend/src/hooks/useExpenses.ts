import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createExpense,
  deleteExpense,
  deleteReceipt,
  getExpense,
  getExpenseSummary,
  listExpenses,
  updateExpense,
  uploadReceipt,
  type ExpenseList,
  type ExpenseListParams,
} from '../api/expenses'
import type { ExpenseInput } from '../types/api'

export const EXPENSES_KEY = ['expenses'] as const

export function useExpenses(params: ExpenseListParams) {
  return useQuery({
    queryKey: [...EXPENSES_KEY, 'list', params],
    queryFn: () => listExpenses(params),
    placeholderData: keepPreviousData,
  })
}

export function useExpense(id: string | undefined) {
  return useQuery({ queryKey: [...EXPENSES_KEY, 'detail', id], queryFn: () => getExpense(id!), enabled: !!id })
}

export function useExpenseSummary() {
  return useQuery({ queryKey: [...EXPENSES_KEY, 'summary'], queryFn: () => getExpenseSummary() })
}

/** Any change can move list totals, the summary and the detail: refresh all of them. */
function useExpenseMutation<TArgs, TResult>(fn: (args: TArgs) => Promise<TResult>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: EXPENSES_KEY }),
  })
}

export const useCreateExpense = () => useExpenseMutation((input: ExpenseInput) => createExpense(input))
export const useUpdateExpense = () =>
  useExpenseMutation(({ id, input }: { id: string; input: Partial<ExpenseInput> }) => updateExpense(id, input))
/** Delete: drop its row from cached lists right away, then refresh lists and the summary.
 *  The deleted record's detail query is left alone (refetching it would only 404); it is
 *  garbage-collected once nothing uses it. */
export function useDeleteExpense() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => deleteExpense(id),
    onSuccess: (_result, id) => {
      queryClient.setQueriesData<ExpenseList>({ queryKey: [...EXPENSES_KEY, 'list'] }, (old) =>
        old ? { ...old, data: old.data.filter((e) => e.id !== id) } : old,
      )
      void queryClient.invalidateQueries({ queryKey: [...EXPENSES_KEY, 'list'] })
      void queryClient.invalidateQueries({ queryKey: [...EXPENSES_KEY, 'summary'] })
    },
  })
}
export const useUploadReceipt = () =>
  useExpenseMutation(({ expenseId, file }: { expenseId: string; file: File }) => uploadReceipt(expenseId, file))
export const useDeleteReceipt = () =>
  useExpenseMutation(({ expenseId, receiptId }: { expenseId: string; receiptId: string }) =>
    deleteReceipt(expenseId, receiptId),
  )
