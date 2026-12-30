import { useMutation } from '@tanstack/react-query'
import { resendVerification } from '../../api/auth'
import { errorMessage } from '../../api/client'

/** Shown until the account's email is verified (security: an unverified address can't invite). */
export function VerifyEmailBanner({ email }: { email: string }) {
  const resend = useMutation({ mutationFn: resendVerification })
  return (
    <p className="view-only-banner verify-email-banner" role="status">
      Please verify your email address ({email}): we sent you a link.{' '}
      {resend.isSuccess ? (
        <span>Sent. Check your inbox.</span>
      ) : (
        <button
          type="button"
          className="btn-link"
          onClick={() => resend.mutate()}
          disabled={resend.isPending}
        >
          {resend.isPending ? 'Sending…' : 'Resend verification email'}
        </button>
      )}
      {resend.isError && <span className="field-error"> {errorMessage(resend.error)}</span>}
    </p>
  )
}
