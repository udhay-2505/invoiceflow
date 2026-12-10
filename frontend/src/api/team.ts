import type {
  ApiSuccess,
  InvitationPreview,
  InvitationSendResult,
  TeamListing,
  TeamMember,
  User,
  WorkspaceRole,
  WorkspaceSummary,
} from '../types/api'
import { fetchCsrf } from './auth'
import { api } from './client'

// --- workspaces + switcher ---

export async function getWorkspaces(): Promise<WorkspaceSummary[]> {
  const { data } = await api.get<ApiSuccess<WorkspaceSummary[]>>('/workspaces/')
  return data.data
}

export async function switchWorkspace(workspaceId: string): Promise<User> {
  const { data } = await api.post<ApiSuccess<User>>('/workspaces/switch/', { workspace_id: workspaceId })
  return data.data
}

// --- members + invitations ---

export async function getTeam(): Promise<TeamListing> {
  const { data } = await api.get<ApiSuccess<TeamListing>>('/workspaces/members/')
  return data.data
}

export async function changeMemberRole(membershipId: string, role: WorkspaceRole): Promise<TeamMember> {
  const { data } = await api.patch<ApiSuccess<TeamMember>>(`/workspaces/members/${membershipId}/`, { role })
  return data.data
}

export async function removeMember(membershipId: string): Promise<void> {
  await api.delete(`/workspaces/members/${membershipId}/`)
}

export async function inviteMember(email: string, role: 'admin' | 'member'): Promise<InvitationSendResult> {
  const { data } = await api.post<ApiSuccess<InvitationSendResult>>('/workspaces/invitations/', { email, role })
  return data.data
}

export async function resendInvitation(id: string): Promise<InvitationSendResult> {
  const { data } = await api.post<ApiSuccess<InvitationSendResult>>(`/workspaces/invitations/${id}/resend/`)
  return data.data
}

export async function cancelInvitation(id: string): Promise<void> {
  await api.delete(`/workspaces/invitations/${id}/`)
}

// --- accepting (public) ---

export async function getInvitation(token: string): Promise<InvitationPreview> {
  const { data } = await api.get<ApiSuccess<InvitationPreview>>(`/accept-invite/${encodeURIComponent(token)}/`)
  return data.data
}

export interface AcceptInviteInput {
  first_name?: string
  last_name?: string
  password?: string
}

/** Accept: joins (logged in) or creates the account and logs in (anonymous). */
export async function acceptInvitation(token: string, input: AcceptInviteInput = {}): Promise<User> {
  await fetchCsrf()
  const { data } = await api.post<ApiSuccess<User>>(`/accept-invite/${encodeURIComponent(token)}/`, input)
  return data.data
}
