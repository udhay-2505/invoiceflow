import { useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { acceptInvitation } from '../../api/team'
import { ME_KEY, useMe } from '../../hooks/useAuth'
import { useInvitation } from '../../hooks/useTeam'
import type { ApiErrorBody } from '../../types/api'
import { PageSkeleton } from '../../components/ui/Skeleton'

const ROLE_LABELS = { admin: 'an Admin', member: 'a Member (view only)' } as const

/** /accept-invite/:token — preview an invitation, then join (logged in) or sign up. */
export default function AcceptInvitePage() {
  const { token = '' } = useParams()
  const returnTo = `/accept-invite/${token}/` // back here after logging in
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const invitation = useInvitation(token)
  const me = useMe()
  const [firstName, setFirstName] = useState('')
  const [lastName, setLastName] = useState('')
  const [password, setPassword] = useState('')
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [problem, setProblem] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)

  const accept = async (input = {}) => {
    setBusy(true)
    setProblem(null)
    setFieldErrors({})
    try {
      await acceptInvitation(token, input)
      queryClient.clear() // a different user and/or workspace from now on
      navigate('/dashboard', { replace: true })
      // Make sure the shell reloads in the new workspace context.
      void queryClient.invalidateQueries({ queryKey: ME_KEY })
    } catch (error) {
      if (axios.isAxiosError<ApiErrorBody>(error)) {
        const fields = error.response?.data?.error?.fields
        if (fields) {
          setFieldErrors(
            Object.fromEntries(Object.entries(fields).map(([k, v]) => [k, Array.isArray(v) ? v.join(' ') : String(v)])),
          )
        }
      }
      setProblem(errorMessage(error))
      setBusy(false)
    }
  }

  if (invitation.isPending || me.isPending) {
    return (
      <main className="auth-page">
        <PageSkeleton variant="form" />
      </main>
    )
  }
  if (invitation.isError) {
    const expired =
      axios.isAxiosError<ApiErrorBody>(invitation.error) &&
      invitation.error.response?.data?.error?.code !== 'invitation_accepted'
    return (
      <main className="auth-page">
        <div className="auth-card">
          <h1>{expired ? 'Invitation expired' : 'Invitation already used'}</h1>
          <p>
            {expired
              ? 'This invitation has expired. Ask the person who invited you to send a new one.'
              : errorMessage(invitation.error)}
          </p>
          <Link to="/login" className="btn-secondary">
            Go to log in
          </Link>
        </div>
      </main>
    )
  }

  const invite = invitation.data
  const user = me.data
  const heading = `Join ${invite.workspace_name}`
  const intro = (
    <p>
      {invite.inviter_name ? <strong>{invite.inviter_name}</strong> : 'Someone'} invited you to join{' '}
      <strong>{invite.workspace_name}</strong> on InvoiceFlow as {ROLE_LABELS[invite.role]}.
    </p>
  )

  if (user) {
    const matches = user.email.toLowerCase() === invite.email.toLowerCase()
    return (
      <main className="auth-page">
        <div className="auth-card">
          <h1>{heading}</h1>
          {intro}
          {matches ? (
            <>
              {problem && (
                <p className="form-error" role="alert">
                  {problem}
                </p>
              )}
              <button type="button" className="btn-primary" disabled={busy} onClick={() => void accept()}>
                {busy ? 'Joining…' : heading}
              </button>
            </>
          ) : (
            <p className="form-error" role="alert">
              This invitation was sent to {invite.email}, but you're logged in as {user.email}. Log out and open the
              link again, or ask for an invitation to {user.email}.
            </p>
          )}
        </div>
      </main>
    )
  }

  return (
    <main className="auth-page">
      <form
        className="auth-card"
        noValidate
        onSubmit={(e) => {
          e.preventDefault()
          if (!firstName.trim()) {
            setFieldErrors({ first_name: 'Enter your first name.' })
            return
          }
          void accept({ first_name: firstName.trim(), last_name: lastName.trim(), password })
        }}
      >
        <h1>{heading}</h1>
        {intro}
        {problem && (
          <p className="form-error" role="alert">
            {problem}
            {problem.startsWith('An account with this email already exists') && (
              <>
                {' '}
                <Link to="/login" state={{ from: returnTo }}>Log in</Link>
              </>
            )}
          </p>
        )}
        <label className="field">
          <span>Email</span>
          <input type="email" value={invite.email} readOnly aria-readonly="true" />
        </label>
        <label className="field">
          <span>First name</span>
          <input
            value={firstName}
            onChange={(e) => setFirstName(e.target.value)}
            autoComplete="given-name"
            aria-invalid={!!fieldErrors.first_name}
          />
          {fieldErrors.first_name && <small className="field-error">{fieldErrors.first_name}</small>}
        </label>
        <label className="field">
          <span>Last name</span>
          <input value={lastName} onChange={(e) => setLastName(e.target.value)} autoComplete="family-name" />
        </label>
        <label className="field">
          <span>Password</span>
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete="new-password"
            aria-invalid={!!fieldErrors.password}
          />
          {fieldErrors.password && <small className="field-error">{fieldErrors.password}</small>}
        </label>
        <button type="submit" className="btn-primary" disabled={busy}>
          {busy ? 'Creating account…' : 'Create account and join'}
        </button>
        <p className="auth-switch">
          Already have an account with {invite.email}? <Link to="/login" state={{ from: returnTo }}>Log in</Link>, then open this link again.
        </p>
      </form>
    </main>
  )
}
