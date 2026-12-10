import { useCallback, useState } from 'react'
import { errorMessage } from '../../api/client'
import { Modal } from '../../components/shared/Modal'
import { Toast } from '../../components/shared/Toast'
import { useMe } from '../../hooks/useAuth'
import {
  useCancelInvitation,
  useChangeMemberRole,
  useInviteMember,
  useRemoveMember,
  useResendInvitation,
  useTeam,
} from '../../hooks/useTeam'
import type { InvitationSendResult, TeamMember, WorkspaceRole } from '../../types/api'
import { formatDate } from '../../utils/dates'
import { SettingsTabs } from './SettingsTabs'

const ROLE_LABELS: Record<WorkspaceRole, string> = { owner: 'Owner', admin: 'Admin', member: 'Member' }
const ROLE_HELP = 'Admins can do everything except manage the team. Members can only view.'
const SOLE_OWNER = 'The workspace needs at least one owner. Make someone else an owner first.'

type Notice = { text: string; tone: 'success' | 'info' | 'error' }

/** After an invite/resend: say whether it was emailed; if not, offer the link to copy. */
function sentNotice(result: InvitationSendResult, verb: string): Notice {
  return result.email_sent
    ? { text: `Invitation ${verb} to ${result.invitation.email}.`, tone: 'success' }
    : {
        text: `Invitation ${verb === 'sent' ? 'created' : 'renewed'}, but no email server is configured, so it wasn't emailed. Copy the link below and send it to ${result.invitation.email}.`,
        tone: 'info',
      }
}

function InviteForm({ onResult }: { onResult: (result: InvitationSendResult) => void }) {
  const invite = useInviteMember()
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<'admin' | 'member'>('member')
  const [problem, setProblem] = useState<string | null>(null)

  const submit = async (event: React.FormEvent) => {
    event.preventDefault()
    setProblem(null)
    if (!/^\S+@\S+\.\S+$/.test(email.trim())) {
      setProblem('Enter a valid email address.')
      return
    }
    try {
      const result = await invite.mutateAsync({ email: email.trim(), role })
      setEmail('')
      onResult(result)
    } catch (error) {
      setProblem(errorMessage(error))
    }
  }

  return (
    <form className="form-card team-invite" onSubmit={submit} noValidate aria-labelledby="invite-heading">
      <h2 id="invite-heading">Invite a team member</h2>
      <div className="team-invite-row">
        <label className="field">
          <span>Email</span>
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="name@company.com"
            aria-invalid={!!problem}
            autoComplete="off"
          />
        </label>
        <label className="field">
          <span>Role</span>
          <select value={role} onChange={(e) => setRole(e.target.value as 'admin' | 'member')}>
            <option value="member">Member (view only)</option>
            <option value="admin">Admin</option>
          </select>
        </label>
        <button type="submit" className="btn-primary" disabled={invite.isPending}>
          {invite.isPending ? 'Sending…' : 'Send Invite'}
        </button>
      </div>
      {problem && (
        <p className="form-error" role="alert">
          {problem}
        </p>
      )}
      <p className="muted small">Invitations expire after 7 days.</p>
    </form>
  )
}

function MemberRow({
  member,
  canManage,
  soleOwner,
  onRemove,
  onNotice,
}: {
  member: TeamMember
  canManage: boolean
  soleOwner: boolean
  onRemove: (member: TeamMember) => void
  onNotice: (notice: Notice) => void
}) {
  const changeRole = useChangeMemberRole()
  const locked = soleOwner && member.role === 'owner'
  return (
    <tr>
      <td>
        {member.name || '—'}
        {member.is_you && <span className="muted small"> (you)</span>}
      </td>
      <td>{member.email}</td>
      <td>
        {canManage ? (
          <span title={locked ? SOLE_OWNER : undefined}>
            <select
              aria-label={`Role for ${member.email}`}
              value={member.role}
              disabled={locked || changeRole.isPending}
              onChange={async (e) => {
                const role = e.target.value as WorkspaceRole
                try {
                  await changeRole.mutateAsync({ id: member.id, role })
                  onNotice({ text: `${member.email} is now ${ROLE_LABELS[role].toLowerCase()}.`, tone: 'success' })
                } catch (error) {
                  onNotice({ text: errorMessage(error), tone: 'error' })
                }
              }}
            >
              {(Object.keys(ROLE_LABELS) as WorkspaceRole[]).map((r) => (
                <option key={r} value={r}>
                  {ROLE_LABELS[r]}
                </option>
              ))}
            </select>
          </span>
        ) : (
          ROLE_LABELS[member.role]
        )}
      </td>
      <td>{formatDate(member.joined_at.slice(0, 10))}</td>
      {canManage && (
        <td className="num">
          <span title={locked ? SOLE_OWNER : undefined}>
            <button type="button" className="btn-delete btn-small" disabled={locked} onClick={() => onRemove(member)}>
              Remove
            </button>
          </span>
        </td>
      )}
    </tr>
  )
}

/** Settings → Team (Phase 15). Owners manage the team; everyone else sees it read-only. */
export default function TeamPage() {
  const { data: me } = useMe()
  const { data: team, isPending, isError, error } = useTeam()
  const resend = useResendInvitation()
  const cancel = useCancelInvitation()
  const remove = useRemoveMember()
  const [removing, setRemoving] = useState<TeamMember | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [link, setLink] = useState<string | null>(null)
  const dismiss = useCallback(() => setNotice(null), [])
  const isOwner = me?.role === 'owner'

  const onSendResult = (result: InvitationSendResult, verb: string) => {
    setNotice(sentNotice(result, verb))
    setLink(result.email_sent ? null : (result.accept_url ?? null))
  }

  const confirmRemove = async () => {
    if (!removing) return
    try {
      await remove.mutateAsync(removing.id)
      if (removing.is_you) {
        window.location.assign('/dashboard') // you left this workspace: reload in another one
        return
      }
      setNotice({ text: `${removing.email} was removed from the workspace.`, tone: 'success' })
    } catch (err) {
      setNotice({ text: errorMessage(err), tone: 'error' })
    }
    setRemoving(null)
  }

  const owners = team?.members.filter((m) => m.role === 'owner').length ?? 0

  return (
    <>
      <SettingsTabs />
      <div className="page-header">
        <div>
          <h1>Team</h1>
          <p className="muted">People who can use this workspace. {ROLE_HELP}</p>
        </div>
      </div>
      {isPending ? (
        <p className="muted">Loading…</p>
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : (
        <div className="team-page">
          {isOwner && <InviteForm onResult={(result) => onSendResult(result, 'sent')} />}
          {link && (
            <div className="form-card invite-link">
              <label className="field">
                <span>Invitation link (valid for 7 days)</span>
                <input type="text" value={link} readOnly onFocus={(e) => e.target.select()} />
              </label>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  void navigator.clipboard?.writeText(link)
                  setNotice({ text: 'Link copied.', tone: 'success' })
                }}
              >
                Copy link
              </button>
            </div>
          )}

          <section aria-labelledby="members-heading">
            <h2 id="members-heading">Members</h2>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Name</th>
                    <th scope="col">Email</th>
                    <th scope="col">Role</th>
                    <th scope="col">Joined</th>
                    {isOwner && (
                      <th scope="col" className="num">
                        Actions
                      </th>
                    )}
                  </tr>
                </thead>
                <tbody>
                  {team.members.map((member) => (
                    <MemberRow
                      key={member.id}
                      member={member}
                      canManage={isOwner}
                      soleOwner={owners <= 1}
                      onRemove={setRemoving}
                      onNotice={setNotice}
                    />
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <section aria-labelledby="invitations-heading">
            <h2 id="invitations-heading">Pending invitations</h2>
            {team.invitations.length === 0 ? (
              <p className="muted">No pending invitations.</p>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th scope="col">Email</th>
                      <th scope="col">Role</th>
                      <th scope="col">Invited by</th>
                      <th scope="col">Status</th>
                      {isOwner && (
                        <th scope="col" className="num">
                          Actions
                        </th>
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {team.invitations.map((invitation) => (
                      <tr key={invitation.id}>
                        <td>{invitation.email}</td>
                        <td>{ROLE_LABELS[invitation.role]}</td>
                        <td>{invitation.invited_by ?? '—'}</td>
                        <td>{invitation.status === 'expired' ? 'Expired' : 'Pending'}</td>
                        {isOwner && (
                          <td className="num actions-cell">
                            <button
                              type="button"
                              className="btn-secondary btn-small"
                              disabled={resend.isPending}
                              onClick={async () => {
                                try {
                                  onSendResult(await resend.mutateAsync(invitation.id), 'resent')
                                } catch (err) {
                                  setNotice({ text: errorMessage(err), tone: 'error' })
                                }
                              }}
                            >
                              Resend
                            </button>
                            <button
                              type="button"
                              className="btn-delete btn-small"
                              disabled={cancel.isPending}
                              onClick={async () => {
                                try {
                                  await cancel.mutateAsync(invitation.id)
                                  setNotice({ text: `Invitation to ${invitation.email} cancelled.`, tone: 'success' })
                                } catch (err) {
                                  setNotice({ text: errorMessage(err), tone: 'error' })
                                }
                              }}
                            >
                              Cancel
                            </button>
                          </td>
                        )}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
          {!isOwner && <p className="muted small">Only owners can invite people or change roles.</p>}
        </div>
      )}

      {removing && (
        <Modal title="Remove from workspace?" onClose={() => setRemoving(null)} closeDisabled={remove.isPending}>
          <p>
            {removing.is_you ? (
              <>You will lose access to this workspace.</>
            ) : (
              <>
                <strong>{removing.name || removing.email}</strong> will lose access to this workspace immediately.
              </>
            )}
          </p>
          <div className="form-actions">
            <button type="button" className="btn-secondary" onClick={() => setRemoving(null)} disabled={remove.isPending}>
              Cancel
            </button>
            <button type="button" className="btn-delete" onClick={() => void confirmRemove()} disabled={remove.isPending}>
              {remove.isPending ? 'Removing…' : 'Remove'}
            </button>
          </div>
        </Modal>
      )}
      {notice && <Toast message={notice.text} tone={notice.tone} onDismiss={dismiss} />}
    </>
  )
}
