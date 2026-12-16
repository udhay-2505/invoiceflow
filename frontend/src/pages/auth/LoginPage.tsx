import { useCallback, useEffect, useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import type { LoginInput } from '../../api/auth'
import { errorMessage } from '../../api/client'
import { GoogleSignInButton } from '../../components/shared/GoogleSignInButton'
import { Toast } from '../../components/shared/Toast'
import { useLogin } from '../../hooks/useAuth'
import { applyFieldErrors } from '../../utils/formErrors'

const FIELDS = ['email', 'password'] as const

export default function LoginPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const state = location.state as { from?: string; toast?: string } | null
  const from = state?.from ?? '/dashboard'
  // A one-off message passed in navigation state, e.g. after a password reset.
  const [toast, setToast] = useState<string | null>(state?.toast ?? null)
  const dismissToast = useCallback(() => setToast(null), [])

  useEffect(() => {
    // Drop it from history so a refresh or Back doesn't show it again.
    if (state?.toast) {
      navigate(location.pathname, { replace: true, state: state.from ? { from: state.from } : null })
    }
  }, [state, navigate, location.pathname])
  const loginMutation = useLogin()
  const [formError, setFormError] = useState<string | null>(null)
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<LoginInput>()

  const onGoogleSuccess = useCallback(() => navigate(from, { replace: true }), [navigate, from])

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    try {
      await loginMutation.mutateAsync(values)
      navigate(from, { replace: true })
    } catch (error) {
      if (!applyFieldErrors(error, setError, FIELDS)) setFormError(errorMessage(error))
    }
  })

  return (
    <main className="auth-page">
      <form className="auth-card" onSubmit={onSubmit} noValidate>
        <h1>Log in to InvoiceBook</h1>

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
            aria-invalid={!!errors.email}
            {...register('email', { required: 'Enter your email.' })}
          />
          {errors.email && <small className="field-error">{errors.email.message}</small>}
        </label>

        <label className="field">
          <span>Password</span>
          <input
            type="password"
            autoComplete="current-password"
            aria-invalid={!!errors.password}
            {...register('password', { required: 'Enter your password.' })}
          />
          {errors.password && <small className="field-error">{errors.password.message}</small>}
        </label>

        <Link to="/forgot-password" className="auth-forgot">
          Forgot password?
        </Link>

        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {isSubmitting ? 'Logging in…' : 'Log in'}
        </button>

        <GoogleSignInButton text="signin_with" onSuccess={onGoogleSuccess} onError={setFormError} />

        <p className="auth-switch">
          New to InvoiceBook? <Link to="/register">Create an account</Link>
        </p>
      </form>
      {toast && <Toast message={toast} tone="success" onDismiss={dismissToast} />}
    </main>
  )
}
