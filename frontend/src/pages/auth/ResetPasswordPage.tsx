import axios from 'axios'
import { useId, useState } from 'react'
import { useForm, type UseFormRegisterReturn } from 'react-hook-form'
import { Link, Navigate, useNavigate, useSearchParams } from 'react-router-dom'
import { confirmPasswordReset } from '../../api/auth'
import { errorMessage } from '../../api/client'
import type { ApiErrorBody } from '../../types/api'
import { applyFieldErrors } from '../../utils/formErrors'

interface FormValues {
  new_password: string
  confirm_password: string
}

const FIELDS = ['new_password'] as const
const MIN_LENGTH = 8 // matches the backend's MinimumLengthValidator

export const RESET_SUCCESS_MESSAGE = 'Password reset successful. Please log in.'

/** A password input with a show/hide toggle. */
function PasswordField({
  label,
  registration,
  error,
  shown,
  onToggle,
}: {
  label: string
  registration: UseFormRegisterReturn
  error?: string
  shown: boolean
  onToggle: () => void
}) {
  const id = useId()
  // The toggle sits outside the <label> so it isn't part of the input's accessible name.
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <div className="password-input">
        <input
          id={id}
          type={shown ? 'text' : 'password'}
          autoComplete="new-password"
          aria-invalid={!!error}
          {...registration}
        />
        <button
          type="button"
          className="password-toggle"
          onClick={onToggle}
          aria-pressed={shown}
          aria-label={shown ? `Hide ${label.toLowerCase()}` : `Show ${label.toLowerCase()}`}
        >
          {shown ? 'Hide' : 'Show'}
        </button>
      </div>
      {error && <small className="field-error">{error}</small>}
    </div>
  )
}

/** /reset-password?token=… — the link from a password-reset request. */
export default function ResetPasswordPage() {
  const navigate = useNavigate()
  const [searchParams] = useSearchParams()
  const token = searchParams.get('token') ?? ''
  const [showPasswords, setShowPasswords] = useState(false)
  const [linkExpired, setLinkExpired] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)
  const {
    register,
    handleSubmit,
    setError,
    getValues,
    formState: { errors, isSubmitting },
  } = useForm<FormValues>()

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    setLinkExpired(false)
    try {
      await confirmPasswordReset({ token, new_password: values.new_password })
      navigate('/login', { replace: true, state: { toast: RESET_SUCCESS_MESSAGE } })
    } catch (error) {
      // An invalid/expired/used link comes back as a field error on `token`.
      const tokenRejected =
        axios.isAxiosError<ApiErrorBody>(error) && !!error.response?.data?.error?.fields?.token
      if (tokenRejected) setLinkExpired(true)
      else if (!applyFieldErrors(error, setError, FIELDS)) setFormError(errorMessage(error))
    }
  })

  if (!token) return <Navigate to="/forgot-password" replace />

  const toggle = () => setShowPasswords((shown) => !shown)

  return (
    <main className="auth-page">
      <form className="auth-card" onSubmit={onSubmit} noValidate>
        <h1>Choose a new password</h1>

        {linkExpired && (
          <p className="form-error" role="alert">
            This link has expired. <Link to="/forgot-password">Request a new one.</Link>
          </p>
        )}

        {formError && (
          <p className="form-error" role="alert">
            {formError}
          </p>
        )}

        <PasswordField
          label="New password"
          shown={showPasswords}
          onToggle={toggle}
          error={errors.new_password?.message}
          registration={register('new_password', {
            required: 'Enter a new password.',
            minLength: { value: MIN_LENGTH, message: `Use at least ${MIN_LENGTH} characters.` },
          })}
        />

        <PasswordField
          label="Confirm new password"
          shown={showPasswords}
          onToggle={toggle}
          error={errors.confirm_password?.message}
          registration={register('confirm_password', {
            required: 'Enter the new password again.',
            validate: (value) => value === getValues('new_password') || "Passwords don't match.",
          })}
        />

        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {isSubmitting ? 'Saving…' : 'Reset password'}
        </button>

        <p className="auth-switch">
          <Link to="/login">Back to log in</Link>
        </p>
      </form>
    </main>
  )
}
