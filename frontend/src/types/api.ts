/** Response shapes shared by every endpoint (ARCHITECTURE.md section 10). */

export interface ApiSuccess<T> {
  data: T
}

export interface PageMeta {
  total: number
  page: number
  page_size: number
}

export interface ApiPage<T> {
  data: T[]
  meta: PageMeta
}

export interface ApiErrorBody {
  error: {
    message: string
    code: string
    fields?: Record<string, string[]>
  }
}

export interface HealthResponse {
  status: 'ok'
}

export interface Workspace {
  id: string
  name: string
  legal_name: string
  gstin: string
  address: string
  base_currency: string
  timezone: string
  reminder_window_days: number
}

export interface User {
  id: string
  email: string
  name: string
  phone: string
  role: 'owner'
  workspace: Workspace
}

export type PartyType = 'customer' | 'supplier' | 'both' | 'other'
export type CustomFieldType = 'text' | 'number' | 'date' | 'dropdown'
/** Extra validation on a custom field; '' = none. text: pan/gstin/email/phone, number: amount/integer. */
export type CustomFieldFormat = '' | 'pan' | 'gstin' | 'email' | 'phone' | 'amount' | 'integer'

export interface CustomFieldDefinition {
  id: string
  label: string
  field_type: CustomFieldType
  format: CustomFieldFormat
  dropdown_options: string[] | null
  is_required: boolean
  sort_order: number
  created_at: string
  updated_at: string
}

export interface CustomFieldValue {
  id: string
  definition_id: string
  label: string
  field_type: CustomFieldType
  format: CustomFieldFormat
  value_text: string
}

export interface Party {
  id: string
  type: PartyType
  /** Free-text label when type is 'other' (e.g. "Transporter"); '' otherwise. */
  custom_type: string
  display_name: string
  company_name: string
  contact_person: string
  email: string
  phone: string
  billing_address: string
  gstin: string
  bank_account_number: string
  notes: string
  is_archived: boolean
  custom_values: CustomFieldValue[]
  created_at: string
  updated_at: string
}
