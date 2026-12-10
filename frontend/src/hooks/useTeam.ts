import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  cancelInvitation,
  changeMemberRole,
  getInvitation,
  getTeam,
  getWorkspaces,
  inviteMember,
  removeMember,
  resendInvitation,
} from '../api/team'
import type { WorkspaceRole } from '../types/api'

export const TEAM_KEY = ['team'] as const
export const WORKSPACES_KEY = ['workspaces'] as const

export function useWorkspaces(enabled = true) {
  return useQuery({ queryKey: WORKSPACES_KEY, queryFn: getWorkspaces, enabled, staleTime: 60_000 })
}

export function useTeam() {
  return useQuery({ queryKey: TEAM_KEY, queryFn: getTeam })
}

function useTeamMutation<TArgs, TResult>(fn: (args: TArgs) => Promise<TResult>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: fn,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: TEAM_KEY }),
  })
}

export const useInviteMember = () =>
  useTeamMutation(({ email, role }: { email: string; role: 'admin' | 'member' }) => inviteMember(email, role))
export const useResendInvitation = () => useTeamMutation((id: string) => resendInvitation(id))
export const useCancelInvitation = () => useTeamMutation((id: string) => cancelInvitation(id))
export const useRemoveMember = () => useTeamMutation((id: string) => removeMember(id))
export const useChangeMemberRole = () =>
  useTeamMutation(({ id, role }: { id: string; role: WorkspaceRole }) => changeMemberRole(id, role))

export function useInvitation(token: string | undefined) {
  return useQuery({
    queryKey: ['invitation', token],
    queryFn: () => getInvitation(token!),
    enabled: !!token,
    retry: false,
  })
}
