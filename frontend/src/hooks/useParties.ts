import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createParty,
  deleteParty,
  getParty,
  listCustomTypes,
  listParties,
  updateParty,
  type PartyInput,
  type PartyListParams,
} from '../api/parties'

export const PARTIES_KEY = ['parties'] as const

export function useParties(params: PartyListParams) {
  return useQuery({
    queryKey: [...PARTIES_KEY, 'list', params],
    queryFn: () => listParties(params),
    placeholderData: keepPreviousData,
  })
}

export function useCustomTypes() {
  return useQuery({ queryKey: [...PARTIES_KEY, 'custom-types'], queryFn: listCustomTypes })
}

export function useParty(id: string | undefined) {
  return useQuery({
    queryKey: [...PARTIES_KEY, 'detail', id],
    queryFn: () => getParty(id!),
    enabled: !!id,
  })
}

export function useSaveParty(id?: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (input: PartyInput) => (id ? updateParty(id, input) : createParty(input)),
    onSuccess: (party) => {
      queryClient.setQueryData([...PARTIES_KEY, 'detail', party.id], party)
      queryClient.invalidateQueries({ queryKey: [...PARTIES_KEY, 'list'] })
      queryClient.invalidateQueries({ queryKey: [...PARTIES_KEY, 'custom-types'] })
    },
  })
}

export function useSetArchived(id: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (archived: boolean) => {
      if (archived) {
        await deleteParty(id)
        return getParty(id)
      }
      const current = await getParty(id)
      return updateParty(id, {
        type: current.type,
        custom_type: current.custom_type,
        display_name: current.display_name,
        is_archived: false,
      })
    },
    onSuccess: (party) => {
      queryClient.setQueryData([...PARTIES_KEY, 'detail', id], party)
      queryClient.invalidateQueries({ queryKey: [...PARTIES_KEY, 'list'] })
    },
  })
}

export function useDeleteParty() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (id: string) => deleteParty(id, true),
    onSuccess: (_data, id) => {
      queryClient.removeQueries({ queryKey: [...PARTIES_KEY, 'detail', id] })
      queryClient.invalidateQueries({ queryKey: [...PARTIES_KEY, 'list'] })
      queryClient.invalidateQueries({ queryKey: [...PARTIES_KEY, 'custom-types'] })
    },
  })
}
