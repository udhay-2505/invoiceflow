/**
 * Row state and validation for the line-items editor (kept out of the component file so
 * React fast refresh keeps working).
 */
import type { LineItemInput } from '../../api/invoices'
import type { InvoiceLineItem } from '../../types/api'
import {
  bpsToPercent,
  computeLine,
  normaliseHsn,
  parsePaise,
  parseQuantity,
  percentToBps,
  sumLines,
  ZERO_AMOUNTS,
  type GstTaxType,
  type LineAmounts,
} from '../../utils/lineItems'
import { newUuid } from '../../utils/uuid'

/** One editable row. Numbers stay strings while typing; converted on save. */
export interface LineRow {
  key: string
  item_id: string | null
  description: string
  quantity: string
  unit_price: string
  tax_bps: number
  discount_percent: string
  /** HSN (goods) / SAC (services); optional. Invoices and recurring schedules only. */
  hsn_sac_code: string
  tax_type: GstTaxType
}

/** A blank line; `taxBps` should be the workspace's default tax rate (settings). */
export function emptyRow(taxBps = 1800, taxType: GstTaxType = 'igst'): LineRow {
  return {
    key: newUuid(),
    item_id: null,
    description: '',
    quantity: '1',
    unit_price: '',
    tax_bps: taxBps,
    discount_percent: '0',
    hsn_sac_code: '',
    tax_type: taxType,
  }
}

export function rowsFromLines(lines: InvoiceLineItem[]): LineRow[] {
  return lines.map((line) => ({
    key: line.id,
    item_id: line.item_id,
    description: line.description,
    quantity: line.quantity.replace(/\.?0+$/, '') || '0',
    unit_price: line.unit_price,
    tax_bps: line.tax_rate_bps,
    discount_percent: bpsToPercent(line.discount_bps),
    hsn_sac_code: line.hsn_sac_code ?? '',
    tax_type: line.tax_type ?? 'igst',
  }))
}

/** Client-side check of one row; returns {field: message} (empty = valid). */
function rowErrors(row: LineRow): Record<string, string> {
  const errors: Record<string, string> = {}
  if (!row.description.trim()) errors.description = 'Enter a description.'
  else if (row.description.trim().length > 500) errors.description = 'Keep it under 500 characters.'
  if (parseQuantity(row.quantity) === null) errors.quantity = 'Enter a quantity above 0 (max 3 decimals).'
  if (parsePaise(row.unit_price) === null) errors.unit_price = 'Enter a price, e.g. 1500.00.'
  if (percentToBps(row.discount_percent) === null) errors.discount_bps = '0–100, max 2 decimals.'
  const hsn = normaliseHsn(row.hsn_sac_code)
  if (hsn.length > 20) errors.hsn_sac_code = 'Max 20 characters.'
  else if (!/^[A-Z0-9]*$/.test(hsn)) errors.hsn_sac_code = 'Letters and digits only, e.g. 998314.'
  return errors
}

export function rowAmounts(row: LineRow): LineAmounts | null {
  const price = parsePaise(row.unit_price)
  const qty = parseQuantity(row.quantity)
  const discount = percentToBps(row.discount_percent)
  if (price === null || qty === null || discount === null) return null
  return computeLine(price, qty, row.tax_bps, discount)
}

/** Validate every row. Returns the API payload, or null plus per-row errors. */
export function validateRows(
  rows: LineRow[],
): { lines: LineItemInput[]; errors: null } | { lines: null; errors: Record<string, string> } {
  const errors: Record<string, string> = {}
  rows.forEach((row, index) => {
    for (const [field, message] of Object.entries(rowErrors(row))) errors[`${index}.${field}`] = message
  })
  if (rows.length === 0) errors.line_items = 'Add at least one line item.'
  if (Object.keys(errors).length > 0) return { lines: null, errors }
  const totals = sumLines(rows.map((row) => rowAmounts(row) ?? ZERO_AMOUNTS))
  if (totals.total <= 0n) return { lines: null, errors: { line_items: 'The invoice total must be greater than zero.' } }
  return {
    lines: rows.map((row) => ({
      item_id: row.item_id,
      description: row.description.trim(),
      quantity: row.quantity.trim(),
      unit_price: row.unit_price.replace(/,/g, '').trim(),
      tax_rate_bps: row.tax_bps,
      discount_bps: percentToBps(row.discount_percent) ?? 0,
      hsn_sac_code: normaliseHsn(row.hsn_sac_code),
      tax_type: row.tax_type,
    })),
    errors: null,
  }
}

/** Server field errors ("line_items.0.quantity") -> editor keys ("0.quantity"). */
export function lineErrorsFromApi(fields: Record<string, string[]>): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [key, messages] of Object.entries(fields)) {
    if (key === 'line_items') out.line_items = messages.join(' ')
    else if (key.startsWith('line_items.')) out[key.slice('line_items.'.length)] = messages.join(' ')
  }
  return out
}
