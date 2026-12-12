/**
 * Display formatting shared by every page (Phase 18). Money never goes through floats:
 * API decimal strings and paise integers are formatted with BigInt.
 */
import { formatINR, formatINRFromDecimal } from './money'

// Dates are parsed and printed as UTC so the day never shifts with the browser's timezone.
const DATE_SHORT = new Intl.DateTimeFormat('en-IN', { day: '2-digit', month: 'short', year: 'numeric', timeZone: 'UTC' })
const DATE_LONG = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })
const DATE_DAY_MONTH = new Intl.DateTimeFormat('en-IN', { day: '2-digit', month: 'short', timeZone: 'UTC' })

/**
 * ₹1,23,456.00 for an API decimal string ("123456" or "123456.5"), paise as a bigint, or
 * '—' when there is no amount. Non-INR amounts show the currency code instead of ₹.
 */
export function formatMoney(
  amount: string | bigint | null | undefined,
  currency: string = 'INR',
): string {
  if (amount == null || amount === '') return '—'
  if (typeof amount === 'bigint') return formatINR(amount)
  if (currency !== 'INR') return `${currency} ${amount}`
  try {
    return formatINRFromDecimal(amount)
  } catch {
    return amount
  }
}

/** ₹ from integer paise (number or bigint). */
export function formatMoneyPaise(paise: number | bigint): string {
  return formatINR(paise)
}

/** Paise from an API decimal string, for arithmetic and animation. null if not a number. */
export function decimalToPaise(amount: string | null | undefined): bigint | null {
  if (amount == null) return null
  const match = /^(-)?(\d+)(?:\.(\d{1,2}))?$/.exec(amount.trim())
  if (!match) return null
  const [, sign, whole, fraction = ''] = match
  const paise = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, '0'))
  return sign ? -paise : paise
}

function parseIsoDate(iso: string): Date | null {
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso)
  if (!match) return null
  const [, y, m, d] = match.map(Number)
  return new Date(Date.UTC(y, m - 1, d))
}

/**
 * "02 Dec 2026" (short, the default), "2 December 2026" (long) or "02 Dec" (dayMonth)
 * for a YYYY-MM-DD string. '—' when missing.
 */
export function formatDate(
  iso: string | null | undefined,
  style: 'short' | 'long' | 'dayMonth' = 'short',
): string {
  if (!iso) return '—'
  const date = parseIsoDate(iso)
  if (!date) return iso
  const formatter = style === 'long' ? DATE_LONG : style === 'dayMonth' ? DATE_DAY_MONTH : DATE_SHORT
  return formatter.format(date)
}

/**
 * "42%" or "42.5%" for a number or numeric string. `fromRatio` treats 0.425 as 42.5%.
 * '—' when missing or not a number.
 */
export function formatPercent(
  value: number | string | null | undefined,
  { digits = 0, fromRatio = false }: { digits?: number; fromRatio?: boolean } = {},
): string {
  if (value == null || value === '') return '—'
  const n = typeof value === 'number' ? value : Number(value)
  if (!Number.isFinite(n)) return '—'
  const pct = fromRatio ? n * 100 : n
  return `${pct.toLocaleString('en-IN', { minimumFractionDigits: 0, maximumFractionDigits: digits })}%`
}
