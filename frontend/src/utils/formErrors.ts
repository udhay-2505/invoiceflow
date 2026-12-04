import axios from 'axios'
import type { FieldValues, Path, UseFormSetError } from 'react-hook-form'
import type { ApiErrorBody } from '../types/api'

/**
 * Copies field-level API errors onto matching form fields.
 * Returns true if at least one field error was applied.
 */
export function applyFieldErrors<T extends FieldValues>(
  error: unknown,
  setError: UseFormSetError<T>,
  fieldNames: readonly Path<T>[],
): boolean {
  if (!axios.isAxiosError<ApiErrorBody>(error)) return false
  const fields = error.response?.data?.error?.fields ?? {}
  let applied = false
  for (const name of fieldNames) {
    const messages = fields[name]
    if (messages?.length) {
      setError(name, { type: 'server', message: messages.join(' ') })
      applied = true
    }
  }
  return applied
}
