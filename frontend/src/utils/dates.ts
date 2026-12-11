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
