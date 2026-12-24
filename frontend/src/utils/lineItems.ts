/**
 * Client-side PREVIEW of invoice line maths. The server recomputes everything on save
 * (backend/apps/invoices/line_items.py); this mirrors it exactly, in integers:
 *
 *   subtotal = unit price x quantity
 *   discount = subtotal x discount_bps / 10000
 *   tax      = (subtotal - discount) x tax_bps / 10000
 *   total    = subtotal - discount + tax
 *
 * Each step is rounded half up to the paisa. Never floats.
 */

export interface LineAmounts {
  subtotal: bigint
  discount: bigint
  tax: bigint
  total: bigint
}

export const ZERO_AMOUNTS: LineAmounts = { subtotal: 0n, discount: 0n, tax: 0n, total: 0n }

/** Round n / d half up, for n >= 0 and d > 0. */
function divRound(n: bigint, d: bigint): bigint {
  return (2n * n + d) / (2n * d)
}

/** "1,234.5" -> 123450n paise; null if it isn't a valid non-negative amount (max 2 dp). */
export function parsePaise(value: string): bigint | null {
  const m = /^(\d+)(?:\.(\d{1,2}))?$/.exec(value.replace(/,/g, '').trim())
  return m ? BigInt(m[1]) * 100n + BigInt((m[2] ?? '').padEnd(2, '0')) : null
}

/** "1.255" -> 1255n thousandths; null unless a positive number with at most 3 decimals. */
export function parseQuantity(value: string): bigint | null {
  const m = /^(\d+)(?:\.(\d{1,3}))?$/.exec(value.trim())
  if (!m) return null
  const milli = BigInt(m[1]) * 1000n + BigInt((m[2] ?? '').padEnd(3, '0'))
  return milli > 0n ? milli : null
}

/** "18" / "12.5" / "0.25" percent -> basis points (1800 / 1250 / 25); null if invalid or > 100. */
export function percentToBps(value: string): number | null {
  const text = value.trim() === '' ? '0' : value.trim()
  const m = /^(\d{1,3})(?:\.(\d{1,2}))?$/.exec(text)
  if (!m) return null
  const bps = Number(m[1]) * 100 + Number((m[2] ?? '').padEnd(2, '0'))
  return bps <= 10000 ? bps : null
}

/** 1800 -> "18", 1250 -> "12.5", 25 -> "0.25". */
export function bpsToPercent(bps: number): string {
  const whole = Math.trunc(bps / 100)
  const frac = String(bps % 100).padStart(2, '0').replace(/0+$/, '')
  return frac ? `${whole}.${frac}` : String(whole)
}

export function computeLine(
  unitPricePaise: bigint,
  quantityMilli: bigint,
  taxBps: number,
  discountBps: number,
): LineAmounts {
  const subtotal = divRound(unitPricePaise * quantityMilli, 1000n)
  const discount = divRound(subtotal * BigInt(discountBps), 10000n)
  const afterDiscount = subtotal - discount
  const tax = divRound(afterDiscount * BigInt(taxBps), 10000n)
  return { subtotal, discount, tax, total: afterDiscount + tax }
}

/** How a line's GST is levied: IGST (inter-state) or CGST + SGST (intra-state). */
export type GstTaxType = 'igst' | 'cgst_sgst'

export const GST_TAX_TYPES: { value: GstTaxType; label: string }[] = [
  { value: 'igst', label: 'IGST' },
  { value: 'cgst_sgst', label: 'CGST+SGST' },
]

export interface GstSplit {
  cgst: bigint
  sgst: bigint
  igst: bigint
}

export const ZERO_SPLIT: GstSplit = { cgst: 0n, sgst: 0n, igst: 0n }

/** Same rule as the server: CGST = tax / 2 rounded half up, SGST = the rest. */
export function splitTax(tax: bigint, type: GstTaxType): GstSplit {
  if (type === 'cgst_sgst') {
    const cgst = divRound(tax, 2n)
    return { cgst, sgst: tax - cgst, igst: 0n }
  }
  return { cgst: 0n, sgst: 0n, igst: tax }
}

export function sumSplits(splits: GstSplit[]): GstSplit {
  return splits.reduce(
    (acc, s) => ({ cgst: acc.cgst + s.cgst, sgst: acc.sgst + s.sgst, igst: acc.igst + s.igst }),
    ZERO_SPLIT,
  )
}

/** HSN/SAC as the server stores it: spaces dropped, uppercased. */
export function normaliseHsn(value: string): string {
  return value.replace(/\s+/g, '').toUpperCase()
}

export function sumLines(lines: LineAmounts[]): LineAmounts {
  return lines.reduce(
    (acc, l) => ({
      subtotal: acc.subtotal + l.subtotal,
      discount: acc.discount + l.discount,
      tax: acc.tax + l.tax,
      total: acc.total + l.total,
    }),
    ZERO_AMOUNTS,
  )
}

/** 123450n -> "1234.50" (the API's decimal-string format). */
export function paiseToDecimal(paise: bigint): string {
  const whole = paise / 100n
  const frac = (paise % 100n).toString().padStart(2, '0')
  return `${whole}.${frac}`
}

/** Standard Indian GST slabs, in basis points. */
export const GST_RATES_BPS = [0, 25, 300, 500, 1200, 1800, 2800]

/** Currencies offered on manual invoices and estimates (amounts are never converted). */
export const CURRENCIES = ['INR', 'USD', 'EUR', 'GBP', 'AED', 'SGD', 'AUD']
