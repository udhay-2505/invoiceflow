/**
 * Form state and checks for shipping invoice details (kept out of the component files so
 * React fast refresh keeps working). Mirrors ShippingDetailsSerializer on the server,
 * which is the one that's enforced.
 */
import type { ShippingDetailsInput } from '../../../api/invoices'
import type { ShippingDetails, WorkspaceSettings } from '../../../types/api'
import { validateGstin, validateIfsc } from '../../../utils/validators'

export type ShippingTextField = Exclude<keyof ShippingDetailsInput, 'container_numbers'>

export interface ShippingFormValues extends Record<ShippingTextField, string> {
  container_numbers: string[]
}

export const BANK_FIELDS = [
  'bank_account_name',
  'bank_account_number',
  'bank_account_type',
  'bank_ifsc',
  'bank_address',
] as const

export const SHIPPING_TEXT_FIELDS: ShippingTextField[] = [
  'consignee_name',
  'consignee_address',
  'consignee_gstin',
  'consignee_state',
  'consignee_state_code',
  'port',
  'vessel_flight',
  'weight',
  'containers_count',
  'cargo_description',
  'be_number',
  'bl_number',
  'doc_number',
  'transport_from',
  'transport_to',
  'invoice_number_prefix',
  'state',
  'state_code',
  'signatory_name',
  'signatory_designation',
  'jurisdiction',
  'bank_account_name',
  'bank_account_number',
  'bank_account_type',
  'bank_ifsc',
  'bank_address',
]

/** Same limits as the model. */
export const MAX_LENGTH: Record<ShippingTextField, number> = {
  consignee_name: 200,
  consignee_address: 2000,
  consignee_gstin: 15,
  consignee_state: 100,
  consignee_state_code: 5,
  port: 200,
  vessel_flight: 200,
  weight: 50,
  containers_count: 50,
  cargo_description: 200,
  be_number: 100,
  bl_number: 100,
  doc_number: 100,
  transport_from: 200,
  transport_to: 200,
  invoice_number_prefix: 20,
  state: 100,
  state_code: 5,
  signatory_name: 200,
  signatory_designation: 100,
  jurisdiction: 200,
  bank_account_name: 200,
  bank_account_number: 50,
  bank_account_type: 50,
  bank_ifsc: 20,
  bank_address: 2000,
}

const CONTAINER_RE = /^[A-Z0-9-]{1,30}$/

export function emptyShipping(): ShippingFormValues {
  const values = Object.fromEntries(SHIPPING_TEXT_FIELDS.map((f) => [f, ''])) as Record<ShippingTextField, string>
  return { ...values, container_numbers: [] }
}

export function shippingFromDetails(details: ShippingDetails): ShippingFormValues {
  const values = emptyShipping()
  for (const field of SHIPPING_TEXT_FIELDS) values[field] = details[field] ?? ''
  values.container_numbers = [...details.container_numbers]
  return values
}

/** New shipping invoices start with the workspace's bank details (Settings > Company profile). */
export function shippingWithWorkspaceBank(values: ShippingFormValues, settings: WorkspaceSettings): ShippingFormValues {
  const blank = BANK_FIELDS.every((field) => !values[field].trim())
  if (!blank) return values
  return { ...values, ...Object.fromEntries(BANK_FIELDS.map((field) => [field, settings[field] ?? ''])) }
}

export const normaliseContainer = (value: string) => value.replace(/\s+/g, '').toUpperCase()

/** Client-side checks; {field: message}, empty when valid. */
export function shippingErrors(values: ShippingFormValues): Record<string, string> {
  const errors: Record<string, string> = {}
  for (const field of SHIPPING_TEXT_FIELDS) {
    if (values[field].trim().length > MAX_LENGTH[field]) errors[field] = `Max ${MAX_LENGTH[field]} characters.`
  }
  const gstin = validateGstin(values.consignee_gstin)
  if (gstin !== true) errors.consignee_gstin = gstin
  const ifsc = validateIfsc(values.bank_ifsc)
  if (ifsc !== true) errors.bank_ifsc = ifsc
  const bad = values.container_numbers.map(normaliseContainer).filter((n) => n && !CONTAINER_RE.test(n))
  if (bad.length) errors.container_numbers = `Letters, digits and hyphens only: ${bad.slice(0, 3).join(', ')}`
  return errors
}

export function shippingPayload(values: ShippingFormValues): ShippingDetailsInput {
  const payload: ShippingDetailsInput = {}
  for (const field of SHIPPING_TEXT_FIELDS) payload[field] = values[field].trim()
  payload.container_numbers = values.container_numbers.map(normaliseContainer).filter(Boolean)
  return payload
}

/** Server errors "shipping_details.port" (create) or "port" (PUT) -> form keys. */
export function shippingErrorsFromApi(fields: Record<string, string[]>, prefix = ''): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [key, messages] of Object.entries(fields)) {
    if (prefix && !key.startsWith(prefix)) continue
    const name = key.slice(prefix.length).split('.')[0]
    if ((SHIPPING_TEXT_FIELDS as string[]).includes(name) || name === 'container_numbers') {
      out[name] = messages.join(' ')
    }
  }
  return out
}
