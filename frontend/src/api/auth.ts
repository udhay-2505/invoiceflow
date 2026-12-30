import type { ApiSuccess, User } from '../types/api'
import { api } from './client'

export interface LoginInput {
  email: string
  password: string
}

export interface RegisterInput extends LoginInput {
  name: string
  workspace_name: string
}

/** Seeds the csrftoken cookie. The client interceptor sends it back as X-CSRFToken. */
export async function fetchCsrf(): Promise<void> {
  await api.get('/auth/csrf/')
}

export async function getMe(): Promise<User> {
  const { data } = await api.get<ApiSuccess<User>>('/auth/me/')
  return data.data
}

export async function login(input: LoginInput): Promise<User> {
  await fetchCsrf()
  const { data } = await api.post<ApiSuccess<User>>('/auth/login/', input)
  return data.data
}

export async function register(input: RegisterInput): Promise<User> {
  await fetchCsrf()
  const { data } = await api.post<ApiSuccess<User>>('/auth/register/', input)
  return data.data
}

export async function logout(): Promise<void> {
  await api.post('/auth/logout/')
}

/** Ask for a reset link. Always 202, whether or not the email has an account. */
export async function requestPasswordReset(email: string): Promise<void> {
  await fetchCsrf()
  await api.post('/auth/password/reset/request/', { email })
}

export interface PasswordResetConfirmInput {
  token: string
  new_password: string
}

/** Redeem a reset link's token. 204 on success; 422 for a bad/expired token or weak password. */
export async function confirmPasswordReset(input: PasswordResetConfirmInput): Promise<void> {
  await fetchCsrf()
  await api.post('/auth/password/reset/confirm/', input)
}

/** Sign in or sign up with a Google ID token from Google Identity Services. Same session as login. */
export async function googleSignIn(credential: string): Promise<User> {
  await fetchCsrf()
  const { data } = await api.post<ApiSuccess<User>>('/auth/google/', { credential })
  return data.data
}

/** Redeem an email-verification link's token. 422 (field `token`) for a bad/expired link. */
export async function verifyEmail(token: string): Promise<{ email: string; email_verified: true }> {
  await fetchCsrf()
  const { data } = await api.post<ApiSuccess<{ email: string; email_verified: true }>>(
    '/auth/verify-email/',
    { token },
  )
  return data.data
}

/** Email a fresh verification link to the logged-in user. */
export async function resendVerification(): Promise<void> {
  await api.post('/auth/verify-email/resend/')
}
