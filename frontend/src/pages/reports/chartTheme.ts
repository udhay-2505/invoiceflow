/** Series and colours shared by the report charts (CSS variables in index.css). */

export interface Series {
  key: string
  name: string
  /** CSS colour, e.g. var(--chart-in). */
  color: string
  swatch: string
}

export const REVENUE: Series = { key: 'revenue', name: 'Revenue', color: 'var(--chart-in)', swatch: 'swatch-in' }
export const COSTS: Series = { key: 'cost', name: 'Costs', color: 'var(--chart-out)', swatch: 'swatch-out' }
export const CASH_IN: Series = { key: 'cash_in', name: 'Cash in', color: 'var(--chart-in)', swatch: 'swatch-in' }
export const CASH_OUT: Series = { key: 'cash_out', name: 'Cash out', color: 'var(--chart-out)', swatch: 'swatch-out' }

export type MonthRow = { label: string } & Record<string, number | string>

/** Aging bucket colours, by bucket order (current → 90+), then "no due date". */
export const AGING_COLORS = [
  'var(--aging-1)',
  'var(--aging-2)',
  'var(--aging-3)',
  'var(--aging-4)',
  'var(--aging-5)',
  'var(--aging-none)',
]
