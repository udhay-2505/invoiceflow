import type {
  ApiSuccess,
  CustomFieldDefinition,
  CustomFieldFormat,
  CustomFieldType,
} from '../types/api'
import { api } from './client'

export interface CustomFieldInput {
  label: string
  field_type: CustomFieldType
  format: CustomFieldFormat
  dropdown_options: string[] | null
  is_required: boolean
  sort_order: number
}

export async function listCustomFields(): Promise<CustomFieldDefinition[]> {
  const { data } = await api.get<ApiSuccess<CustomFieldDefinition[]>>('/custom-fields/')
  return data.data
}

export async function createCustomField(input: CustomFieldInput): Promise<CustomFieldDefinition> {
  const { data } = await api.post<ApiSuccess<CustomFieldDefinition>>('/custom-fields/', input)
  return data.data
}

export async function updateCustomField(
  id: string,
  input: CustomFieldInput,
): Promise<CustomFieldDefinition> {
  const { data } = await api.put<ApiSuccess<CustomFieldDefinition>>(`/custom-fields/${id}/`, input)
  return data.data
}

export async function deleteCustomField(id: string): Promise<void> {
  await api.delete(`/custom-fields/${id}/`)
}
