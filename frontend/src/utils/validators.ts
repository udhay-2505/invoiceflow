/**
 * Party field validators for inline form feedback. These mirror
 * backend/apps/parties/validators.py; the backend is the one that's enforced.
 *
 * Each validator follows react-hook-form's `validate` contract: return `true` when the
 * value is valid (blank counts as valid; `required` is handled separately), otherwise
 * the error message to show.
 */
import type { CustomFieldDefinition, CustomFieldFormat } from '../types/api'

export type Validator = (value: string) => true | string

const GSTIN_CHARS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ'
const PAN_RE = /^[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z]$/
const GSTIN_RE = /^\d{2}[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/
// Pragmatic check; the server runs Django's full email validator.
const EMAIL_RE = /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)*\.[A-Za-z]{2,}$/
const PHONE_CHARS_RE = /^\+?[0-9 ()\-.]+$/
const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/
const DECIMAL_RE = /^-?\d+(\.\d+)?$/

const blank = (v: string | undefined | null) => !v || v.trim() === ''

/** Strip Indian/Western digit grouping: "1,50,000.50" -> "150000.50". */
const ungroup = (v: string) => v.trim().replace(/,/g, '')

export function gstinCheckChar(first14: string): string {
  let total = 0
  for (let i = 0; i < first14.length; i++) {
    const product = GSTIN_CHARS.indexOf(first14[i]) * (i % 2 === 0 ? 1 : 2)
    total += Math.floor(product / 36) + (product % 36)
  }
  return GSTIN_CHARS[(36 - (total % 36)) % 36]
}

export const validateGstin: Validator = (value) => {
  if (blank(value)) return true
  const gstin = value.trim().toUpperCase()
  if (!GSTIN_RE.test(gstin)) return 'Enter a valid 15-character GSTIN, e.g. 27AAPFU0939F1ZV.'
  if (gstinCheckChar(gstin.slice(0, 14)) !== gstin[14])
    return "This GSTIN's check digit is wrong. Please re-check it."
  return true
}

export const validatePan: Validator = (value) =>
  blank(value) || PAN_RE.test(value.trim().toUpperCase())
    ? true
    : 'Enter a valid 10-character PAN, e.g. ABCPE1234F.'

const IFSC_RE = /^[A-Z]{4}0[A-Z0-9]{6}$/

export const validateIfsc: Validator = (value) =>
  blank(value) || IFSC_RE.test(value.trim().toUpperCase())
    ? true
    : 'Enter an 11-character IFSC, e.g. HDFC0001234.'

export const validateEmail: Validator = (value) =>
  blank(value) || EMAIL_RE.test(value.trim()) ? true : 'Enter a valid email address.'

export const validatePhone: Validator = (value) => {
  if (blank(value)) return true
  const phone = value.trim().replace(/\s+/g, ' ')
  if (!PHONE_CHARS_RE.test(phone)) return 'Use digits, spaces, +, -, ( ) only.'
  const digits = phone.replace(/\D/g, '').length
  if (digits < 7 || digits > 15) return 'Enter a phone number with 7–15 digits.'
  if (phone.length > 20) return 'Phone number is too long (20 characters max).'
  return true
}

export const validateBankAccount: Validator = (value) =>
  blank(value) || /^\d{9,18}$/.test(value.replace(/[\s-]/g, ''))
    ? true
    : 'Enter a bank account number of 9–18 digits.'

export const validateNumber: Validator = (value) => {
  if (blank(value)) return true
  const n = ungroup(value)
  if (!DECIMAL_RE.test(n)) return 'Enter a valid number.'
  if (Math.abs(Number(n)) >= 1e15) return 'This number is too large.'
  return true
}

export const validateInteger: Validator = (value) => {
  if (blank(value)) return true
  const n = ungroup(value)
  if (!DECIMAL_RE.test(n)) return 'Enter a valid number.'
  if (!/^-?\d+(\.0+)?$/.test(n)) return 'Enter a whole number.'
  if (Math.abs(Number(n)) >= 1e15) return 'This number is too large.'
  return true
}

export const validateAmount: Validator = (value) => {
  if (blank(value)) return true
  const n = ungroup(value)
  if (!DECIMAL_RE.test(n)) return 'Enter a valid amount.'
  if (n.startsWith('-')) return "Amount can't be negative."
  const [whole, fraction = ''] = n.split('.')
  if (fraction.replace(/0+$/, '').length > 2) return 'Use at most 2 decimal places.'
  if (whole.replace(/^0+/, '').length > 13) return 'This amount is too large.'
  return true
}

export const validateIsoDate: Validator = (value) => {
  if (blank(value)) return true
  if (!ISO_DATE_RE.test(value)) return 'Enter a date as YYYY-MM-DD.'
  const [y, m, d] = value.split('-').map(Number)
  const date = new Date(Date.UTC(y, m - 1, d))
  const real = date.getUTCFullYear() === y && date.getUTCMonth() === m - 1 && date.getUTCDate() === d
  return real ? true : 'Enter a valid date.'
}

export const maxLength =
  (limit: number): Validator =>
  (value) =>
    (value ?? '').trim().length <= limit ? true : `Keep this under ${limit} characters.`

const FORMAT_VALIDATORS: Record<Exclude<CustomFieldFormat, ''>, Validator> = {
  pan: validatePan,
  gstin: validateGstin,
  email: validateEmail,
  phone: validatePhone,
  amount: validateAmount,
  integer: validateInteger,
}

/** The validator for one custom field, from its type, format and required flag. */
export function customFieldValidator(definition: CustomFieldDefinition): Validator {
  return (raw) => {
    const value = raw ?? ''
    if (blank(value)) return definition.is_required ? `${definition.label} is required.` : true
    if (definition.format) return FORMAT_VALIDATORS[definition.format](value)
    switch (definition.field_type) {
      case 'number':
        return validateNumber(value)
      case 'date':
        return validateIsoDate(value)
      case 'dropdown':
        return (definition.dropdown_options ?? []).includes(value)
          ? true
          : 'Choose one of the listed options.'
      default:
        return maxLength(1000)(value)
    }
  }
}

/** Example input shown as a placeholder for formatted fields. */
export const FORMAT_PLACEHOLDERS: Partial<Record<CustomFieldFormat, string>> = {
  pan: 'ABCPE1234F',
  gstin: '27AAPFU0939F1ZV',
  email: 'name@example.com',
  phone: '+91 98765 43210',
  amount: '1,50,000.00',
  integer: '0',
}
