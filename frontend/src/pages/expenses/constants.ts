import type { ExpenseCategory, ExpensePaymentMethod } from '../../types/api'

export const CATEGORY_LABELS: Record<ExpenseCategory, string> = {
  office_supplies: 'Office Supplies',
  travel: 'Travel & Transport',
  meals: 'Meals & Entertainment',
  software: 'Software & Subscriptions',
  utilities: 'Utilities',
  rent: 'Rent & Facilities',
  salaries: 'Salaries & Wages',
  marketing: 'Marketing & Advertising',
  equipment: 'Equipment & Hardware',
  professional_services: 'Professional Services',
  taxes: 'Taxes & Fees',
  other: 'Other',
}

export const METHOD_LABELS: Record<ExpensePaymentMethod, string> = {
  cash: 'Cash',
  bank_transfer: 'Bank Transfer',
  upi: 'UPI',
  credit_card: 'Credit Card',
  debit_card: 'Debit Card',
  cheque: 'Cheque',
  other: 'Other',
}

export const CATEGORIES = Object.keys(CATEGORY_LABELS) as ExpenseCategory[]
export const METHODS = Object.keys(METHOD_LABELS) as ExpensePaymentMethod[]

export function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1_048_576) return `${(bytes / 1024).toFixed(0)} KB`
  return `${(bytes / 1_048_576).toFixed(1)} MB`
}

/** "1234.5" style input -> valid amount? (the server does the paise conversion). */
export const AMOUNT_RE = /^\d{1,13}(\.\d{1,2})?$/
