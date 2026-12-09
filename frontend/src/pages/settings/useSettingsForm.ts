import axios from 'axios'
import type { FieldValues, Path, UseFormSetError } from 'react-hook-form'
import { errorMessage } from '../../api/client'
import type { ApiErrorBody } from '../../types/api'

/** Apply a settings API error to the form; returns a message for anything not field-level. */
export function applySettingsErrors<T extends FieldValues>(
  error: unknown,
  setError: UseFormSetError<T>,
  fields: readonly string[],
): string | null {
  const apiFields = axios.isAxiosError<ApiErrorBody>(error) ? (error.response?.data?.error?.fields ?? {}) : {}
  let applied = false
  for (const [name, messages] of Object.entries(apiFields)) {
    if (fields.includes(name)) {
      setError(name as Path<T>, { type: 'server', message: messages.join(' ') })
      applied = true
    }
  }
  return applied ? null : errorMessage(error)
}
