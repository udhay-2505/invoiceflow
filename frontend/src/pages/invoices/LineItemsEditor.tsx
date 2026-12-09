import { useId, useMemo } from 'react'
import { useItems } from '../../hooks/useItems'
import { useTaxRates, useWorkspaceSettings } from '../../hooks/useSettings'
import type { Item } from '../../types/api'
import {
  bpsToPercent,
  GST_RATES_BPS,
  paiseToDecimal,
  sumLines,
  ZERO_AMOUNTS,
} from '../../utils/lineItems'
import { formatAmount } from './format'
import { emptyRow, rowAmounts, type LineRow } from './lineRows'

/**
 * Editable table of invoice lines with live totals. A PREVIEW only: the server recomputes
 * every amount when the invoice is saved. Typing a catalog item's name in Description
 * offers it as a suggestion; picking one fills its price and GST rate.
 */
export function LineItemsEditor({
  rows,
  onChange,
  errors,
  currency,
}: {
  rows: LineRow[]
  onChange: (rows: LineRow[]) => void
  errors: Record<string, string>
  currency: string
}) {
  const listId = useId()
  const { data: catalog } = useItems({ page_size: 100 })
  const items = useMemo(() => catalog?.data ?? [], [catalog])
  // The workspace's tax rates (Settings → Tax Rates); standard GST slabs until they load.
  const { data: taxRates } = useTaxRates()
  const defaultTax = useWorkspaceSettings().data?.default_tax_rate_bps ?? 1800
  const rateOptions = useMemo(() => {
    const configured = taxRates?.length ? taxRates.map((r) => r.rate_bps) : GST_RATES_BPS
    return [...new Set(configured)].sort((a, b) => a - b)
  }, [taxRates])
  const amounts = rows.map(rowAmounts)
  const totals = sumLines(amounts.map((a) => a ?? ZERO_AMOUNTS))
  const money = (paise: bigint) => formatAmount(paiseToDecimal(paise), currency)

  const update = (index: number, patch: Partial<LineRow>) =>
    onChange(rows.map((row, i) => (i === index ? { ...row, ...patch } : row)))

  const onDescription = (index: number, value: string) => {
    const match: Item | undefined = items.find((item) => item.name === value)
    if (match && match.id !== rows[index].item_id) {
      update(index, {
        description: match.name,
        item_id: match.id,
        unit_price: match.unit_price,
        tax_bps: match.gst_rate_bps,
      })
    } else {
      update(index, { description: value })
    }
  }

  const error = (index: number, field: string) => errors[`${index}.${field}`]

  return (
    <div className="line-items">
      <datalist id={listId}>
        {items.map((item) => (
          <option key={item.id} value={item.name}>
            {`${formatAmount(item.unit_price)} / ${item.unit} · GST ${bpsToPercent(item.gst_rate_bps)}%`}
          </option>
        ))}
      </datalist>

      {errors.line_items && (
        <p className="form-error" role="alert">
          {errors.line_items}
        </p>
      )}

      <div className="table-wrap">
        <table className="table line-items-table">
          <thead>
            <tr>
              <th scope="col">Item / description</th>
              <th scope="col" className="num">Qty</th>
              <th scope="col" className="num">Unit price</th>
              <th scope="col" className="num">GST %</th>
              <th scope="col" className="num">Discount %</th>
              <th scope="col" className="num">Line total</th>
              <th scope="col">
                <span className="sr-only">Remove</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => {
              const lineNo = index + 1
              const gstOptions = rateOptions.includes(row.tax_bps)
                ? rateOptions
                : [...rateOptions, row.tax_bps].sort((a, b) => a - b)
              return (
                <tr key={row.key}>
                  <td>
                    <input
                      list={listId}
                      value={row.description}
                      placeholder="Search items or type a description"
                      aria-label={`Line ${lineNo} description`}
                      aria-invalid={!!error(index, 'description')}
                      maxLength={500}
                      onChange={(e) => onDescription(index, e.target.value)}
                    />
                    {row.item_id && <small className="muted">From catalog</small>}
                    {error(index, 'description') && (
                      <small className="field-error">{error(index, 'description')}</small>
                    )}
                  </td>
                  <td className="num">
                    <input
                      inputMode="decimal"
                      value={row.quantity}
                      aria-label={`Line ${lineNo} quantity`}
                      aria-invalid={!!error(index, 'quantity')}
                      onChange={(e) => update(index, { quantity: e.target.value })}
                    />
                    {error(index, 'quantity') && (
                      <small className="field-error">{error(index, 'quantity')}</small>
                    )}
                  </td>
                  <td className="num">
                    <input
                      inputMode="decimal"
                      value={row.unit_price}
                      placeholder="0.00"
                      aria-label={`Line ${lineNo} unit price`}
                      aria-invalid={!!error(index, 'unit_price')}
                      onChange={(e) => update(index, { unit_price: e.target.value })}
                    />
                    {error(index, 'unit_price') && (
                      <small className="field-error">{error(index, 'unit_price')}</small>
                    )}
                  </td>
                  <td className="num">
                    <select
                      value={row.tax_bps}
                      aria-label={`Line ${lineNo} GST rate`}
                      onChange={(e) => update(index, { tax_bps: Number(e.target.value) })}
                    >
                      {gstOptions.map((bps) => (
                        <option key={bps} value={bps}>
                          {bpsToPercent(bps)}%
                        </option>
                      ))}
                    </select>
                    {error(index, 'tax_rate_bps') && (
                      <small className="field-error">{error(index, 'tax_rate_bps')}</small>
                    )}
                  </td>
                  <td className="num">
                    <input
                      inputMode="decimal"
                      value={row.discount_percent}
                      aria-label={`Line ${lineNo} discount percent`}
                      aria-invalid={!!error(index, 'discount_bps')}
                      onChange={(e) => update(index, { discount_percent: e.target.value })}
                    />
                    {error(index, 'discount_bps') && (
                      <small className="field-error">{error(index, 'discount_bps')}</small>
                    )}
                  </td>
                  <td className="num line-total">{amounts[index] ? money(amounts[index].total) : '—'}</td>
                  <td>
                    <button
                      type="button"
                      className="btn-link danger"
                      onClick={() => onChange(rows.filter((_, i) => i !== index))}
                      disabled={rows.length === 1}
                      title={rows.length === 1 ? 'An invoice needs at least one line' : undefined}
                      aria-label={`Remove line ${lineNo}`}
                    >
                      Remove
                    </button>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      <div className="line-items-footer">
        <button type="button" className="btn-secondary" onClick={() => onChange([...rows, emptyRow(defaultTax)])}>
          + Add line
        </button>
        <dl className="line-items-summary" aria-live="polite">
          <div>
            <dt>Subtotal</dt>
            <dd>{money(totals.subtotal)}</dd>
          </div>
          {totals.discount > 0n && (
            <div>
              <dt>Discount</dt>
              <dd>−{money(totals.discount)}</dd>
            </div>
          )}
          <div>
            <dt>Total tax</dt>
            <dd>{money(totals.tax)}</dd>
          </div>
          <div className="grand-total">
            <dt>Grand total</dt>
            <dd>{money(totals.total)}</dd>
          </div>
        </dl>
      </div>
      <p className="muted small">Totals are a preview; they're recalculated when you save.</p>
    </div>
  )
}
