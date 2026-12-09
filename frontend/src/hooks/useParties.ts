import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createParty,
  deleteParty,
  getParty,
  listCustomTypes,
  listParties,
  updateParty,
  generatePortalLink,
  revokePortalLink,
  getClientPortal,
  unsubscribe,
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

/** Generate/regenerate or revoke a party's client portal link. */
export function usePortalLink(partyId: string) {
  const queryClient = useQueryClient()
  const refresh = () => queryClient.invalidateQueries({ queryKey: PARTIES_KEY })
  const generate = useMutation({ mutationFn: () => generatePortalLink(partyId), onSuccess: refresh })
  const revoke = useMutation({ mutationFn: () => revokePortalLink(partyId), onSuccess: refresh })
  return { generate, revoke }
}

/** Turn automated payment reminders on/off for a party. */
export function useReminderOptOut(partyId: string) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: (optOut: boolean) => updateParty(partyId, { reminder_opt_out: optOut }),
    onSuccess: (party) => {
      queryClient.setQueryData([...PARTIES_KEY, 'detail', partyId], party)
      queryClient.invalidateQueries({ queryKey: [...PARTIES_KEY, 'list'] })
    },
  })
}

export function useClientPortal(token: string | undefined) {
  return useQuery({
    queryKey: ['client-portal', token],
    queryFn: () => getClientPortal(token!),
    enabled: !!token,
    retry: false,
  })
}

export function useUnsubscribe(token: string | undefined) {
  return useQuery({
    queryKey: ['unsubscribe', token],
    queryFn: () => unsubscribe(token!),
    enabled: !!token,
    retry: false,
    staleTime: Infinity,
  })
}
