import axios, { AxiosError } from 'axios'
import type { ApiErrorBody } from '../types/api'

const SAFE_METHODS = new Set(['get', 'head', 'options'])

function readCookie(name: string): string | null {
  const match = document.cookie.split('; ').find((row) => row.startsWith(`${name}=`))
  return match ? decodeURIComponent(match.slice(name.length + 1)) : null
}

export const api = axios.create({
  baseURL: '/api',
  withCredentials: true,
  headers: { Accept: 'application/json' },
})

api.interceptors.request.use((config) => {
  const method = (config.method ?? 'get').toLowerCase()
  if (!SAFE_METHODS.has(method)) {
    const token = readCookie('csrftoken')
    if (token) config.headers.set('X-CSRFToken', token)
  }
  return config
})

const PUBLIC_PATHS = ['/login', '/register', '/forgot-password', '/reset-password', '/verify-email', '/estimate-portal', '/invoice-portal', '/client-portal', '/unsubscribe', '/accept-invite']

api.interceptors.response.use(
  (response) => response,
  (error: AxiosError<ApiErrorBody>) => {
    const onPublicPage = PUBLIC_PATHS.some((p) => window.location.pathname.startsWith(p))
    if (error.response?.status === 401 && !onPublicPage) {
      window.location.assign('/login')
    }
    return Promise.reject(error)
  },
)

/** The human-readable message from an API error, or a generic fallback. */
export function errorMessage(error: unknown): string {
  if (axios.isAxiosError<ApiErrorBody>(error)) {
    return error.response?.data?.error?.message ?? 'Could not reach the server.'
  }
  return 'Something went wrong.'
}

/** The machine-readable code from an API error ({"error": {"code"}}), if any. */
export function errorCode(error: unknown): string | undefined {
  if (axios.isAxiosError<ApiErrorBody>(error)) return error.response?.data?.error?.code
  return undefined
}
