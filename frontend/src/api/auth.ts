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
