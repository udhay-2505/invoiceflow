import type {
  ApiSuccess,
  Expense,
  ExpenseCategory,
  ExpenseDetail,
  ExpenseInput,
  ExpenseListMeta,
  ExpensePaymentMethod,
  ExpenseReceipt,
  ExpenseSummary,
} from '../types/api'
import { api } from './client'

export interface ExpenseListParams {
  category?: ExpenseCategory | ''
  payment_method?: ExpensePaymentMethod | ''
  date_from?: string
  date_to?: string
  search?: string
  ordering?: '-date' | 'date' | '-total' | 'total'
  page?: number
}

export interface ExpenseList {
  data: Expense[]
  meta: ExpenseListMeta
}

function clean(params: object) {
  return Object.fromEntries(Object.entries(params).filter(([, v]) => v !== '' && v !== undefined && v !== null))
}

export async function listExpenses(params: ExpenseListParams): Promise<ExpenseList> {
  const { data } = await api.get<ExpenseList>('/expenses/', { params: clean(params) })
  return data
}

export async function getExpense(id: string): Promise<ExpenseDetail> {
  const { data } = await api.get<ApiSuccess<ExpenseDetail>>(`/expenses/${id}/`)
  return data.data
}

export async function createExpense(input: ExpenseInput): Promise<ExpenseDetail> {
  const { data } = await api.post<ApiSuccess<ExpenseDetail>>('/expenses/', input)
  return data.data
}

export async function updateExpense(id: string, input: Partial<ExpenseInput>): Promise<ExpenseDetail> {
  const { data } = await api.patch<ApiSuccess<ExpenseDetail>>(`/expenses/${id}/`, input)
  return data.data
}

export async function deleteExpense(id: string): Promise<void> {
  await api.delete(`/expenses/${id}/`)
}

export async function uploadReceipt(expenseId: string, file: File): Promise<ExpenseReceipt> {
  const form = new FormData()
  form.append('file', file)
  const { data } = await api.post<ApiSuccess<ExpenseReceipt>>(`/expenses/${expenseId}/receipts/`, form)
  return data.data
}

export async function deleteReceipt(expenseId: string, receiptId: string): Promise<void> {
  await api.delete(`/expenses/${expenseId}/receipts/${receiptId}/`)
}

/** Fetch a receipt (session-authenticated) and save it. */
export async function downloadReceipt(receipt: ExpenseReceipt): Promise<void> {
  const response = await api.get<Blob>(receipt.download_url.replace(/^\/api/, ''), { responseType: 'blob' })
  const href = URL.createObjectURL(response.data)
  const link = document.createElement('a')
  link.href = href
  link.download = receipt.file_name
  document.body.appendChild(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(href), 1000)
}

export async function getExpenseSummary(params: { date_from?: string; date_to?: string } = {}): Promise<ExpenseSummary> {
  const { data } = await api.get<ApiSuccess<ExpenseSummary>>('/expenses/summary/', { params: clean(params) })
  return data.data
}
