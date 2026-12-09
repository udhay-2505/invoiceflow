import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link } from 'react-router-dom'
import { requestPasswordReset } from '../../api/auth'
import { errorMessage } from '../../api/client'
import { applyFieldErrors } from '../../utils/formErrors'
import { validateEmail } from '../../utils/validators'

interface FormValues {
  email: string
}

const FIELDS = ['email'] as const

/** Same wording whatever the email: never confirm or deny that an account exists. */
export const RESET_SENT_MESSAGE = 'If that email exists, a reset link has been sent.'

/** /forgot-password — request a password-reset link. */
export default function ForgotPasswordPage() {
  const [sent, setSent] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>()

  const onSubmit = handleSubmit(async ({ email }) => {
    setFormError(null)
    try {
      await requestPasswordReset(email.trim())
      setSent(true)
    } catch (error) {
      // Only format errors or an unreachable server get here; the API answers the same
      // for known and unknown emails.
      if (!applyFieldErrors(error, setError, FIELDS)) setFormError(errorMessage(error))
    }
  })

  return (
    <main className="auth-page">
      <form className="auth-card" onSubmit={onSubmit} noValidate>
        <h1>Forgot your password?</h1>

        {sent ? (
          <p className="form-success" role="status">
            {RESET_SENT_MESSAGE}
          </p>
        ) : (
          <>
            <p className="auth-intro muted">
              Enter your account's email and we'll send you a link to choose a new password.
            </p>

            {formError && (
              <p className="form-error" role="alert">
                {formError}
              </p>
            )}

            <label className="field">
              <span>Email</span>
              <input
                type="email"
                autoComplete="email"
                autoFocus
                aria-invalid={!!errors.email}
                {...register('email', { required: 'Enter your email.', validate: validateEmail })}
              />
              {errors.email && <small className="field-error">{errors.email.message}</small>}
            </label>

            <button type="submit" className="btn-primary" disabled={isSubmitting}>
              {isSubmitting ? 'Sending…' : 'Send reset link'}
            </button>
          </>
        )}

        <p className="auth-switch">
          <Link to="/login">Back to log in</Link>
        </p>
      </form>
    </main>
  )
}
