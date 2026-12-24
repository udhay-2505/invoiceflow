import { useId, useMemo } from 'react'
import { useItems } from '../../hooks/useItems'
import { useTaxRates, useWorkspaceSettings } from '../../hooks/useSettings'
import type { Item } from '../../types/api'
import {
  bpsToPercent,
  GST_RATES_BPS,
  GST_TAX_TYPES,
  paiseToDecimal,
  splitTax,
  sumLines,
  sumSplits,
  ZERO_AMOUNTS,
  ZERO_SPLIT,
} from '../../utils/lineItems'
import { suggestionNote, type TaxTypeSuggestion } from '../../utils/gst'
import { formatAmount } from './format'
import { emptyRow, rowAmounts, type LineRow } from './lineRows'

/**
 * Editable table of invoice lines with live totals. A PREVIEW only: the server recomputes
 * every amount when the invoice is saved. Typing a catalog item's name in Description
 * offers it as a suggestion; picking one fills its price and GST rate.
 *
 * gst: invoices and recurring schedules also get an HSN/SAC code and an IGST / CGST+SGST
 * toggle per line, and the summary splits the tax by levy (estimates don't).
 * suggestion: the tax type the party's GSTIN implies (null without a party). New lines
 * take it; without one they copy the previous line's type. A note explains it.
 */
export function LineItemsEditor({
  rows,
  onChange,
  errors,
  currency,
  gst = false,
  suggestion = null,
}: {
  rows: LineRow[]
  onChange: (rows: LineRow[]) => void
  errors: Record<string, string>
  currency: string
  gst?: boolean
  suggestion?: TaxTypeSuggestion | null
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
  const split = sumSplits(rows.map((row, i) => (amounts[i] ? splitTax(amounts[i].tax, row.tax_type) : ZERO_SPLIT)))
  const usesSplit = rows.some((row) => row.tax_type === 'cgst_sgst')
  const usesIgst = rows.some((row) => row.tax_type === 'igst')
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
              {gst && (
                <th scope="col" className="hsn-col">
                  HSN/SAC
                </th>
              )}
              <th scope="col" className="num">Qty</th>
              <th scope="col" className="num">Unit price</th>
              <th scope="col" className="num">{gst ? 'GST' : 'GST %'}</th>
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
                  {gst && (
                    <td className="hsn-col">
                      <input
                        value={row.hsn_sac_code}
                        placeholder="Optional"
                        aria-label={`Line ${lineNo} HSN/SAC code`}
                        aria-invalid={!!error(index, 'hsn_sac_code')}
                        maxLength={24}
                        onChange={(e) => update(index, { hsn_sac_code: e.target.value })}
                      />
                      {error(index, 'hsn_sac_code') && (
                        <small className="field-error">{error(index, 'hsn_sac_code')}</small>
                      )}
                    </td>
                  )}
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
                    {gst && (
                      <div className="tax-type-toggle" role="group" aria-label={`Line ${lineNo} tax type`}>
                        {GST_TAX_TYPES.map((option) => (
                          <button
                            key={option.value}
                            type="button"
                            aria-pressed={row.tax_type === option.value}
                            title={option.value === 'igst' ? 'Inter-state supply' : 'Intra-state supply (split equally)'}
                            onClick={() => update(index, { tax_type: option.value })}
                          >
                            {option.label}
                          </button>
                        ))}
                      </div>
                    )}
                    {error(index, 'tax_rate_bps') && (
                      <small className="field-error">{error(index, 'tax_rate_bps')}</small>
                    )}
                    {error(index, 'tax_type') && <small className="field-error">{error(index, 'tax_type')}</small>}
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
        <button type="button" className="btn-secondary" onClick={() =>
            onChange([...rows, emptyRow(defaultTax, suggestion?.taxType ?? rows.at(-1)?.tax_type)])
          }>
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
          {gst ? (
            <>
              {usesSplit && (
                <>
                  <div>
                    <dt>CGST</dt>
                    <dd>{money(split.cgst)}</dd>
                  </div>
                  <div>
                    <dt>SGST</dt>
                    <dd>{money(split.sgst)}</dd>
                  </div>
                </>
              )}
              {usesIgst && (
                <div>
                  <dt>IGST</dt>
                  <dd>{money(split.igst)}</dd>
                </div>
              )}
            </>
          ) : (
            <div>
              <dt>Total tax</dt>
              <dd>{money(totals.tax)}</dd>
            </div>
          )}
          <div className="grand-total">
            <dt>Grand total</dt>
            <dd>{money(totals.total)}</dd>
          </div>
        </dl>
      </div>
      {gst && suggestion && (
        <p className={`tax-type-note${suggestion.detected ? ' detected' : ''}`} role="status">
          {suggestionNote(suggestion)}
          {rows.some((row) => row.tax_type !== suggestion.taxType) && ' Some lines are set differently.'}
        </p>
      )}
      <p className="muted small">Totals are a preview; they're recalculated when you save.</p>
    </div>
  )
}
