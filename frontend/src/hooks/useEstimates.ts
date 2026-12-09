import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  convertEstimate,
  createEstimate,
  deleteEstimate,
  getEstimate,
  getNextEstimateNumber,
  getPortalEstimate,
  listEstimates,
  markEstimate,
  markEstimateSent,
  respondToEstimate,
  sendEstimateEmail,
  updateEstimate,
  type EstimateInput,
  type EstimateListParams,
} from '../api/estimates'
import type { Estimate } from '../types/api'

export const ESTIMATES_KEY = ['estimates'] as const

export function useEstimates(params: EstimateListParams) {
  return useQuery({
    queryKey: [...ESTIMATES_KEY, 'list', params],
    queryFn: () => listEstimates(params),
    placeholderData: keepPreviousData,
  })
}

export function useEstimate(id: string | undefined) {
  return useQuery({
    queryKey: [...ESTIMATES_KEY, 'detail', id],
    queryFn: () => getEstimate(id!),
    enabled: !!id,
  })
}

export function useNextEstimateNumber(enabled: boolean) {
  return useQuery({
    queryKey: [...ESTIMATES_KEY, 'next-number'],
    queryFn: getNextEstimateNumber,
    enabled,
    staleTime: 0,
  })
}

/** Keep the detail cache fresh and refetch lists after any change. */
function useEstimateCache() {
  const queryClient = useQueryClient()
  return (estimate?: Estimate) => {
    if (estimate) queryClient.setQueryData([...ESTIMATES_KEY, 'detail', estimate.id], estimate)
    queryClient.invalidateQueries({ queryKey: [...ESTIMATES_KEY, 'list'] })
    queryClient.invalidateQueries({ queryKey: [...ESTIMATES_KEY, 'next-number'] })
  }
}

export function useSaveEstimate(id?: string) {
  const update = useEstimateCache()
  return useMutation({
    mutationFn: (input: EstimateInput) => (id ? updateEstimate(id, input) : createEstimate(input)),
    onSuccess: (estimate) => update(estimate),
  })
}

export function useMarkEstimateSent() {
  const update = useEstimateCache()
  return useMutation({
    mutationFn: (id: string) => markEstimateSent(id),
    onSuccess: (result) => update(result.estimate),
  })
}

export function useMarkEstimate() {
  const update = useEstimateCache()
  return useMutation({
    mutationFn: ({ id, outcome }: { id: string; outcome: 'accepted' | 'rejected' }) =>
      markEstimate(id, outcome),
    onSuccess: (estimate) => update(estimate),
  })
}

export function useConvertEstimate() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => convertEstimate(id),
    onSuccess: (_result, id) => {
      queryClient.invalidateQueries({ queryKey: [...ESTIMATES_KEY, 'detail', id] })
      queryClient.invalidateQueries({ queryKey: [...ESTIMATES_KEY, 'list'] })
      queryClient.invalidateQueries({ queryKey: ['invoices'] })
      queryClient.invalidateQueries({ queryKey: ['dashboard'] })
    },
  })
}

export function useDeleteEstimate() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => deleteEstimate(id),
    onSuccess: (_result, id) => {
      queryClient.removeQueries({ queryKey: [...ESTIMATES_KEY, 'detail', id] })
      queryClient.invalidateQueries({ queryKey: [...ESTIMATES_KEY, 'list'] })
    },
  })
}

export function usePortalEstimate(token: string | undefined) {
  return useQuery({
    queryKey: ['estimate-portal', token],
    queryFn: () => getPortalEstimate(token!),
    enabled: !!token,
    retry: false,
  })
}

export function useRespondToEstimate(token: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: ({ action, message }: { action: 'accept' | 'reject'; message: string }) =>
      respondToEstimate(token, action, message),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['estimate-portal', token] }),
  })
}

export function useSendEstimateEmail() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => sendEstimateEmail(id),
    onSuccess: (_result, id) => {
      queryClient.invalidateQueries({ queryKey: [...ESTIMATES_KEY, 'detail', id] })
      queryClient.invalidateQueries({ queryKey: [...ESTIMATES_KEY, 'list'] })
    },
  })
}
