import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { createGoal, deleteGoal, listGoals, updateGoal } from '../api/goals'
import type { GoalInput } from '../types/reports'
import { DASHBOARD_KEY } from './useDashboard'

export const GOALS_KEY = ['goals'] as const

export function useGoals() {
  return useQuery({ queryKey: GOALS_KEY, queryFn: listGoals })
}

function useRefresh() {
  const qc = useQueryClient()
  return () =>
    Promise.all([
      qc.invalidateQueries({ queryKey: GOALS_KEY }),
      qc.invalidateQueries({ queryKey: [...DASHBOARD_KEY, 'kpis'] }),
    ])
}

/** Create, or (with an id) update the label / target. */
export function useSaveGoal(id?: string) {
  const refresh = useRefresh()
  return useMutation({
    mutationFn: (input: GoalInput) =>
      id ? updateGoal(id, { label: input.label, target_value: input.target_value }) : createGoal(input),
    onSuccess: refresh,
  })
}

export function useDeleteGoal() {
  const refresh = useRefresh()
  return useMutation({ mutationFn: deleteGoal, onSuccess: refresh })
}
