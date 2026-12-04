import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import {
  createCustomField,
  deleteCustomField,
  listCustomFields,
  updateCustomField,
  type CustomFieldInput,
} from '../api/customFields'
import { PARTIES_KEY } from './useParties'

export const CUSTOM_FIELDS_KEY = ['custom-fields'] as const

export function useCustomFields() {
  return useQuery({ queryKey: CUSTOM_FIELDS_KEY, queryFn: listCustomFields, staleTime: 60_000 })
}

function useInvalidate() {
  const queryClient = useQueryClient()
  return () => {
    queryClient.invalidateQueries({ queryKey: CUSTOM_FIELDS_KEY })
    // Labels/values shown on parties may change (or disappear on delete).
    queryClient.invalidateQueries({ queryKey: PARTIES_KEY })
  }
}

export function useSaveCustomField(id?: string) {
  const invalidate = useInvalidate()
  return useMutation({
    mutationFn: (input: CustomFieldInput) =>
      id ? updateCustomField(id, input) : createCustomField(input),
    onSuccess: invalidate,
  })
}

export function useDeleteCustomField() {
  const invalidate = useInvalidate()
  return useMutation({ mutationFn: deleteCustomField, onSuccess: invalidate })
}
