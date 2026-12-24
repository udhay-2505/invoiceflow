/** Date presets for the invoice Excel export. Dates are YYYY-MM-DD strings. */

export type ExportRangePreset = 'this_month' | 'last_month' | 'this_year' | 'custom'
export type ExportStatus = 'all' | 'paid' | 'unpaid' | 'overdue'

export const RANGE_PRESETS: { value: ExportRangePreset; label: string }[] = [
  { value: 'this_month', label: 'This month' },
  { value: 'last_month', label: 'Last month' },
  { value: 'this_year', label: 'This year' },
  { value: 'custom', label: 'Custom' },
]

export const EXPORT_STATUSES: { value: ExportStatus; label: string }[] = [
  { value: 'all', label: 'All' },
  { value: 'paid', label: 'Paid' },
  { value: 'unpaid', label: 'Unpaid' },
  { value: 'overdue', label: 'Overdue' },
]

const pad = (n: number) => String(n).padStart(2, '0')
const iso = (year: number, month: number, day: number) => `${year}-${pad(month)}-${pad(day)}`
/** Day 0 of the next month is the last day of this one (month is 1-based). */
const lastDay = (year: number, month: number) => new Date(Date.UTC(year, month, 0)).getUTCDate()

/** The from/to range of a preset, given today (YYYY-MM-DD, workspace timezone). */
export function presetRange(preset: Exclude<ExportRangePreset, 'custom'>, today: string): { from: string; to: string } {
  const [year, month] = today.split('-').map(Number)
  if (preset === 'this_year') return { from: iso(year, 1, 1), to: iso(year, 12, 31) }
  if (preset === 'this_month') return { from: iso(year, month, 1), to: iso(year, month, lastDay(year, month)) }
  const [y, m] = month === 1 ? [year - 1, 12] : [year, month - 1]
  return { from: iso(y, m, 1), to: iso(y, m, lastDay(y, m)) }
}

/** The list's status chip, mapped onto the export's coarser statuses. */
export function exportStatusFor(listStatus: string): ExportStatus {
  if (listStatus === 'paid' || listStatus === 'overdue') return listStatus
  if (listStatus === 'unpaid' || listStatus === 'partially_paid') return 'unpaid'
  return 'all'
}
