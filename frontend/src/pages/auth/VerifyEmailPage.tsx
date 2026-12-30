import { useQueryClient } from '@tanstack/react-query'
import axios from 'axios'
import { useEffect, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { verifyEmail } from '../../api/auth'
import { errorMessage } from '../../api/client'
import { ME_KEY } from '../../hooks/useAuth'
import type { ApiErrorBody } from '../../types/api'

type State = { kind: 'checking' } | { kind: 'done'; email: string } | { kind: 'failed'; message: string }

/** /verify-email?token=… — the link from the "verify your email" message. Works logged out. */
export default function VerifyEmailPage() {
  const [searchParams] = useSearchParams()
  const token = searchParams.get('token') ?? ''
  const queryClient = useQueryClient()
  const [state, setState] = useState<State>(() =>
    token ? { kind: 'checking' } : { kind: 'failed', message: 'This link is incomplete.' },
  )
  const sent = useRef(false) // StrictMode runs effects twice in development

  useEffect(() => {
    if (!token || sent.current) return
    sent.current = true
    verifyEmail(token)
      .then(({ email }) => {
        setState({ kind: 'done', email })
        void queryClient.invalidateQueries({ queryKey: ME_KEY })
      })
      .catch((error: unknown) => {
        const tokenRejected =
          axios.isAxiosError<ApiErrorBody>(error) && !!error.response?.data?.error?.fields?.token
        setState({
          kind: 'failed',
          message: tokenRejected
            ? 'This link is invalid or has expired.'
            : errorMessage(error),
        })
      })
  }, [token, queryClient])

  return (
    <main className="auth-page">
      <div className="auth-card">
        <h1>Verify your email</h1>
        {state.kind === 'checking' && <p role="status">Checking your link…</p>}
        {state.kind === 'done' && (
          <p role="status">
            Thanks: <strong>{state.email}</strong> is verified.
          </p>
        )}
        {state.kind === 'failed' && (
          <p className="form-error" role="alert">
            {state.message} Log in and use “Resend verification email” to get a new link.
          </p>
        )}
        <p className="auth-switch">
          <Link to="/">Go to InvoiceBook</Link>
        </p>
      </div>
    </main>
  )
}
