/** Date display helpers. API dates are ISO "YYYY-MM-DD" strings with no time component. */

const DISPLAY = new Intl.DateTimeFormat('en-IN', {
  day: '2-digit',
  month: 'short',
  year: 'numeric',
  timeZone: 'UTC',
})

/** "2026-11-28" -> "28 Nov 2026". Parsed as UTC so the day never shifts with the browser's timezone. */
export function formatDate(isoDate: string | null | undefined): string {
  if (!isoDate) return '—'
  const [y, m, d] = isoDate.split('-').map(Number)
  if (!y || !m || !d) return isoDate
  return DISPLAY.format(new Date(Date.UTC(y, m - 1, d)))
}

/** Local calendar date as "YYYY-MM-DD" (no timezone shift). */
export function isoDate(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
}

// --- Indian fiscal year (1 Apr – 31 Mar) ----------------------------------------------
// The backend's dashboard periods (services/analytics.py: resolve_period, fiscal_year_label)
// follow the same rule and label format.

export interface FiscalYear {
  /** 1 April, local midnight. */
  from: Date
  /** 31 March of the next calendar year, local midnight. */
  to: Date
  /** e.g. "FY 2026–27" */
  label: string
}

/** fiscalYearLabel(2026) → "FY 2026–27". */
export function fiscalYearLabel(startYear: number): string {
  return `FY ${startYear}–${String((startYear + 1) % 100).padStart(2, '0')}`
}

/** The calendar year in which the fiscal year containing `today` started:
 * April onwards → this year; January–March → last year. */
export function fiscalYearStart(today: Date = new Date()): number {
  return today.getMonth() >= 3 ? today.getFullYear() : today.getFullYear() - 1
}

export function fiscalYear(startYear: number): FiscalYear {
  return {
    from: new Date(startYear, 3, 1),
    to: new Date(startYear + 1, 2, 31),
    label: fiscalYearLabel(startYear),
  }
}

export function currentFiscalYear(today: Date = new Date()): FiscalYear {
  return fiscalYear(fiscalYearStart(today))
}

export function lastFiscalYear(today: Date = new Date()): FiscalYear {
  return fiscalYear(fiscalYearStart(today) - 1)
}
