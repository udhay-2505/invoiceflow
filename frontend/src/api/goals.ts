import type { ApiSuccess } from '../types/api'
import type { FinancialGoal, GoalInput } from '../types/reports'
import { api } from './client'

export async function listGoals(): Promise<FinancialGoal[]> {
  const { data } = await api.get<ApiSuccess<FinancialGoal[]>>('/goals/')
  return data.data
}

export async function createGoal(input: GoalInput): Promise<FinancialGoal> {
  const { data } = await api.post<ApiSuccess<FinancialGoal>>('/goals/', input)
  return data.data
}

/** Only the label and target can change once a goal is set. */
export async function updateGoal(id: string, input: Pick<GoalInput, 'label' | 'target_value'>): Promise<FinancialGoal> {
  const { data } = await api.patch<ApiSuccess<FinancialGoal>>(`/goals/${id}/`, input)
  return data.data
}

export async function deleteGoal(id: string): Promise<void> {
  await api.delete(`/goals/${id}/`)
}
