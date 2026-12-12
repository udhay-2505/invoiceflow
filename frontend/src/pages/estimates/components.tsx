import { Badge, type BadgeTone } from '../../components/ui/Badge'
import type { EstimateStatus, InvoiceLineItem } from '../../types/api'
import { bpsToPercent } from '../../utils/lineItems'
import { formatAmount } from '../invoices/format'
import { ESTIMATE_STATUS_LABELS } from './labels'

const ESTIMATE_TONES: Record<EstimateStatus, BadgeTone> = {
  draft: 'neutral',
  sent: 'info',
  accepted: 'success',
  rejected: 'danger',
  expired: 'warning',
  converted: 'accent',
}

/** Colour + text label (never colour alone). */
export function EstimateStatusBadge({ status }: { status: EstimateStatus; large?: boolean }) {
  return <Badge tone={ESTIMATE_TONES[status]}>{ESTIMATE_STATUS_LABELS[status]}</Badge>
}

type DisplayLine = Pick<
  InvoiceLineItem,
  'description' | 'quantity' | 'unit_price' | 'tax_rate_bps' | 'tax_amount' | 'discount_bps' | 'discount' | 'line_total'
>

/** Read-only lines table with totals (estimate detail and the public portal). */
export function EstimateLinesTable({
  lines,
  currency,
  totals,
}: {
  lines: DisplayLine[]
  currency: string
  totals: { subtotal: string; discount: string; tax_amount: string; total: string }
}) {
  const money = (amount: string) => formatAmount(amount, currency)
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr>
            <th scope="col">Description</th>
            <th scope="col" className="num">Qty</th>
            <th scope="col" className="num">Unit price</th>
            <th scope="col" className="num">Tax</th>
            <th scope="col" className="num">Discount</th>
            <th scope="col" className="num">Amount</th>
          </tr>
        </thead>
        <tbody>
          {lines.map((line, index) => (
            <tr key={index}>
              <td>{line.description}</td>
              <td className="num">{line.quantity.replace(/\.?0+$/, '')}</td>
              <td className="num">{money(line.unit_price)}</td>
              <td className="num">
                {bpsToPercent(line.tax_rate_bps)}%<div className="muted small">{money(line.tax_amount)}</div>
              </td>
              <td className="num">
                {line.discount_bps ? (
                  <>
                    {bpsToPercent(line.discount_bps)}%<div className="muted small">−{money(line.discount)}</div>
                  </>
                ) : (
                  <span className="muted">—</span>
                )}
              </td>
              <td className="num">{money(line.line_total)}</td>
            </tr>
          ))}
        </tbody>
        <tfoot className="totals-foot">
          <tr>
            <th scope="row" colSpan={5} className="num">
              Subtotal
            </th>
            <td className="num">{money(totals.subtotal)}</td>
          </tr>
          {totals.discount !== '0.00' && (
            <tr>
              <th scope="row" colSpan={5} className="num">
                Discount
              </th>
              <td className="num">−{money(totals.discount)}</td>
            </tr>
          )}
          <tr>
            <th scope="row" colSpan={5} className="num">
              Tax
            </th>
            <td className="num">{money(totals.tax_amount)}</td>
          </tr>
          <tr className="grand-total-row">
            <th scope="row" colSpan={5} className="num">
              Total
            </th>
            <td className="num">
              <strong>{money(totals.total)}</strong>
            </td>
          </tr>
        </tfoot>
      </table>
    </div>
  )
}
