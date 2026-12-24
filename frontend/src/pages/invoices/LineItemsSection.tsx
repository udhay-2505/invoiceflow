import axios from 'axios'
import { useState } from 'react'
import { errorMessage } from '../../api/client'
import { invoiceOverpaymentFrom, type InvoiceOverpayment, type LineItemInput } from '../../api/invoices'
import { Modal } from '../../components/shared/Modal'
import { useReplaceLineItems } from '../../hooks/useInvoices'
import type { ApiErrorBody, Invoice } from '../../types/api'
import { formatINR } from '../../utils/money'
import { bpsToPercent } from '../../utils/lineItems'
import { formatAmount } from './format'
import { LineItemsEditor } from './LineItemsEditor'
import { lineErrorsFromApi, rowsFromLines, validateRows, type LineRow } from './lineRows'

/** "Line Items" tab of a manually created invoice: the lines, and editing them.
 *  readOnly: no Edit button (a pending invoice's lines can't be edited until it's confirmed). */
export function LineItemsSection({ invoice, readOnly = false }: { invoice: Invoice; readOnly?: boolean }) {
  const lines = invoice.line_items ?? []
  const replace = useReplaceLineItems(invoice.id)
  const [rows, setRows] = useState<LineRow[] | null>(null) // null = not editing
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [formError, setFormError] = useState<string | null>(null)
  const [overpayment, setOverpayment] = useState<{
    lines: LineItemInput[]
    details: InvoiceOverpayment
  } | null>(null)
  const money = (amount: string) => formatAmount(amount, invoice.currency)
  const hasHsn = lines.some((line) => line.hsn_sac_code)
  const usesSplit = lines.some((line) => line.tax_type === 'cgst_sgst')
  const usesIgst = lines.some((line) => line.tax_type === 'igst')
  const hasDiscount = lines.some((line) => line.discount_bps)
  const columns = 5 + (hasHsn ? 1 : 0) + (hasDiscount ? 1 : 0)
  const summary = invoice.gst_summary

  const startEditing = () => {
    setRows(rowsFromLines(lines))
    setErrors({})
    setFormError(null)
  }

  const save = async (payload: LineItemInput[], confirmed = false) => {
    setFormError(null)
    try {
      await replace.mutateAsync({ lines: payload, confirmed })
      setOverpayment(null)
      setRows(null)
    } catch (error) {
      const details = invoiceOverpaymentFrom(error)
      if (details) {
        setOverpayment({ lines: payload, details })
        return
      }
      setOverpayment(null)
      const fields = axios.isAxiosError<ApiErrorBody>(error)
        ? (error.response?.data?.error?.fields ?? {})
        : {}
      const fromApi = lineErrorsFromApi(fields)
      if (Object.keys(fromApi).length) setErrors(fromApi)
      else setFormError(errorMessage(error))
    }
  }

  const onSave = () => {
    if (!rows) return
    const checked = validateRows(rows)
    setErrors(checked.errors ?? {})
    if (checked.lines) void save(checked.lines)
  }

  if (rows) {
    return (
      <section className="card card-wide" aria-labelledby="line-items-heading">
        <h2 id="line-items-heading">Edit line items</h2>
        {formError && (
          <p className="form-error" role="alert">
            {formError}
          </p>
        )}
        <LineItemsEditor rows={rows} onChange={setRows} errors={errors} currency={invoice.currency}
          gst
          suggestion={
            invoice.suggested_tax_type
              ? { taxType: invoice.suggested_tax_type, detected: !!invoice.tax_type_auto_detected }
              : null
          }
        />
        <div className="form-actions">
          <button type="button" className="btn-secondary" onClick={() => setRows(null)} disabled={replace.isPending}>
            Cancel
          </button>
          <button type="button" className="btn-primary" onClick={onSave} disabled={replace.isPending}>
            {replace.isPending ? 'Saving…' : 'Save line items'}
          </button>
        </div>

        {overpayment && (
          <Modal title="Total below amount paid?" onClose={() => setOverpayment(null)} closeDisabled={replace.isPending}>
            <p>
              Payments of <strong>{formatINR(overpayment.details.totalPaidPaise)}</strong> are already
              recorded. A total of <strong>{formatINR(overpayment.details.newTotalPaise)}</strong> would
              make this invoice overpaid by{' '}
              <strong>
                {formatINR(overpayment.details.totalPaidPaise - overpayment.details.newTotalPaise)}
              </strong>
              .
            </p>
            <div className="form-actions">
              <button
                type="button"
                className="btn-secondary"
                onClick={() => setOverpayment(null)}
                disabled={replace.isPending}
              >
                Keep editing
              </button>
              <button
                type="button"
                className="btn-primary"
                onClick={() => void save(overpayment.lines, true)}
                disabled={replace.isPending}
              >
                {replace.isPending ? 'Saving…' : 'Save as overpaid'}
              </button>
            </div>
          </Modal>
        )}
      </section>
    )
  }

  return (
    <section className="card card-wide" aria-labelledby="line-items-heading">
      <div className="section-header">
        <h2 id="line-items-heading">Line items</h2>
        {!readOnly && (
          <span title={invoice.is_archived ? 'Unarchive the invoice to edit its line items.' : undefined}>
            <button type="button" className="btn-secondary" onClick={startEditing} disabled={invoice.is_archived}>
              Edit line items
            </button>
          </span>
        )}
      </div>
      <div className="table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Description</th>
              {hasHsn && <th scope="col">HSN/SAC</th>}
              <th scope="col" className="num">Qty</th>
              <th scope="col" className="num">Unit price</th>
              <th scope="col" className="num">Tax</th>
              {hasDiscount && (
                <th scope="col" className="num">
                  Discount
                </th>
              )}
              <th scope="col" className="num">Line total</th>
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => (
              <tr key={line.id}>
                <td>{line.description}</td>
                {hasHsn && <td>{line.hsn_sac_code || <span className="muted">—</span>}</td>}
                <td className="num">{line.quantity.replace(/\.?0+$/, '')}</td>
                <td className="num">{money(line.unit_price)}</td>
                <td className="num">
                  {line.tax_type === 'cgst_sgst' ? (
                    <div className="gst-levies">
                      <span>CGST {line.cgst_rate}%</span>
                      <span>{money(line.cgst_amount ?? '0')}</span>
                      <span>SGST {line.sgst_rate}%</span>
                      <span>{money(line.sgst_amount ?? '0')}</span>
                    </div>
                  ) : (
                    <>
                      {line.tax_type ? 'IGST ' : ''}
                      {bpsToPercent(line.tax_rate_bps)}%
                      <div className="muted small">{money(line.tax_amount)}</div>
                    </>
                  )}
                </td>
                {hasDiscount && (
                  <td className="num">
                    {line.discount_bps ? (
                      <>
                        {bpsToPercent(line.discount_bps)}%<div className="muted small">−{money(line.discount)}</div>
                      </>
                    ) : (
                      <span className="muted">—</span>
                    )}
                  </td>
                )}
                <td className="num">
                  <strong>{money(line.line_total)}</strong>
                </td>
              </tr>
            ))}
          </tbody>
          <tfoot>
            {summary && usesSplit && (
              <>
                <tr>
                  <th scope="row" colSpan={columns - 1} className="num muted">
                    CGST
                  </th>
                  <td className="num">{money(summary.cgst)}</td>
                </tr>
                <tr>
                  <th scope="row" colSpan={columns - 1} className="num muted">
                    SGST
                  </th>
                  <td className="num">{money(summary.sgst)}</td>
                </tr>
              </>
            )}
            {summary && usesIgst && (
              <tr>
                <th scope="row" colSpan={columns - 1} className="num muted">
                  IGST
                </th>
                <td className="num">{money(summary.igst)}</td>
              </tr>
            )}
            <tr>
              <th scope="row" colSpan={columns - 1} className="num">
                {summary ? 'Grand total' : 'Total'}
              </th>
              <td className="num">
                <strong>{money(invoice.total ?? '0')}</strong>
              </td>
            </tr>
          </tfoot>
        </table>
      </div>
    </section>
  )
}
