import { useCallback, useState } from 'react'
import { useForm } from 'react-hook-form'
import { Link, useNavigate } from 'react-router-dom'
import type { RegisterInput } from '../../api/auth'
import { errorMessage } from '../../api/client'
import { GoogleSignInButton } from '../../components/shared/GoogleSignInButton'
import { useRegister } from '../../hooks/useAuth'
import { applyFieldErrors } from '../../utils/formErrors'

const FIELDS = ['name', 'email', 'password', 'workspace_name'] as const

export default function RegisterPage() {
  const navigate = useNavigate()
  const registerMutation = useRegister()
  const [formError, setFormError] = useState<string | null>(null)
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<RegisterInput>()

  const onGoogleSuccess = useCallback(() => navigate('/dashboard', { replace: true }), [navigate])

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    try {
      await registerMutation.mutateAsync(values)
      navigate('/dashboard', { replace: true })
    } catch (error) {
      if (!applyFieldErrors(error, setError, FIELDS)) setFormError(errorMessage(error))
    }
  })

  return (
    <main className="auth-page">
      <form className="auth-card" onSubmit={onSubmit} noValidate>
        <h1>Create your account</h1>

        {formError && (
          <p className="form-error" role="alert">
            {formError}
          </p>
        )}

        <label className="field">
          <span>Your name</span>
          <input
            autoComplete="name"
            aria-invalid={!!errors.name}
            {...register('name', { required: 'Enter your name.' })}
          />
          {errors.name && <small className="field-error">{errors.name.message}</small>}
        </label>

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
            autoComplete="new-password"
            aria-invalid={!!errors.password}
            {...register('password', {
              required: 'Choose a password.',
              minLength: { value: 8, message: 'Use at least 8 characters.' },
            })}
          />
          {errors.password && <small className="field-error">{errors.password.message}</small>}
        </label>

        <label className="field">
          <span>Business name</span>
          <input
            autoComplete="organization"
            aria-invalid={!!errors.workspace_name}
            {...register('workspace_name', { required: 'Enter your business name.' })}
          />
          {errors.workspace_name && (
            <small className="field-error">{errors.workspace_name.message}</small>
          )}
        </label>

        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {isSubmitting ? 'Creating account…' : 'Create account'}
        </button>

        <GoogleSignInButton text="signup_with" onSuccess={onGoogleSuccess} onError={setFormError} />

        <p className="auth-switch">
          Already have an account? <Link to="/login">Log in</Link>
        </p>
      </form>
    </main>
  )
}
