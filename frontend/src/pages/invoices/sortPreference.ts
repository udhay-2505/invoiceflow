/** The invoice list's sort, persisted in localStorage so it survives reloads. */

export const SORT_STORAGE_KEY = 'invoiceflow_invoice_sort'
export const SORT_COLUMNS = [
  'invoice_date',
  'due_date',
  'total_paise',
  'invoice_number',
  'party__display_name',
] as const
export type SortColumn = (typeof SORT_COLUMNS)[number]
export type SortDirection = 'asc' | 'desc'
export interface SortPreference {
  column: SortColumn
  direction: SortDirection
}

export const DEFAULT_SORT: SortPreference = { column: 'invoice_date', direction: 'desc' }

/** "-invoice_date" -> {invoice_date, desc}; null if it isn't a known sort. */
export function parseSort(value: string | null | undefined): SortPreference | null {
  if (!value) return null
  const direction: SortDirection = value.startsWith('-') ? 'desc' : 'asc'
  const column = value.replace(/^-/, '') as SortColumn
  return SORT_COLUMNS.includes(column) ? { column, direction } : null
}

export function toSortParam({ column, direction }: SortPreference): string {
  return direction === 'desc' ? `-${column}` : column
}

export function loadSort(): SortPreference {
  try {
    const stored = JSON.parse(localStorage.getItem(SORT_STORAGE_KEY) ?? 'null') as unknown
    if (
      stored &&
      typeof stored === 'object' &&
      SORT_COLUMNS.includes((stored as SortPreference).column) &&
      ['asc', 'desc'].includes((stored as SortPreference).direction)
    ) {
      return stored as SortPreference
    }
  } catch {
    // unavailable (private mode) or corrupt: fall back to the default
  }
  return DEFAULT_SORT
}

export function saveSort(sort: SortPreference): void {
  try {
    localStorage.setItem(SORT_STORAGE_KEY, JSON.stringify(sort))
  } catch {
    // storage unavailable: the sort still applies for this visit
  }
}
