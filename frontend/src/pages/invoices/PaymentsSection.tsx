import { useCallback, useState } from 'react'
import { exportPaymentsCsv } from '../../api/exports'
import { errorMessage } from '../../api/client'
import { Modal } from '../../components/shared/Modal'
import { Toast } from '../../components/shared/Toast'
import { useDeletePayment, usePayments } from '../../hooks/usePayments'
import type { Invoice, Payment } from '../../types/api'
import { formatDate } from '../../utils/dates'
import { formatAmount, PAYMENT_METHOD_LABELS } from './format'
import { PaymentForm } from './PaymentForm'

type Dialog = { kind: 'add' } | { kind: 'edit'; payment: Payment } | { kind: 'delete'; payment: Payment }

/** Payment history, balance summary and add/edit/delete for a confirmed invoice.
 *  `readOnly` (archived invoices) hides every write action; the server enforces it too. */
export function PaymentsSection({ invoice, readOnly = false }: { invoice: Invoice; readOnly?: boolean }) {
  const { data, isPending, isError, error } = usePayments(invoice.id)
  const remove = useDeletePayment(invoice.id)
  const [dialog, setDialog] = useState<Dialog | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [exporting, setExporting] = useState(false)
  const [exportError, setExportError] = useState<string | null>(null)
  const dismissExportError = useCallback(() => setExportError(null), [])

  const onExport = async () => {
    setExporting(true)
    setExportError(null)
    try {
      await exportPaymentsCsv({ invoice_id: invoice.id })
    } catch {
      setExportError('Export failed — please try again')
    } finally {
      setExporting(false)
    }
  }

  const payments = data?.payments ?? []
  const balance = data?.balance
  const overpaid = balance?.overpaid && balance.overpaid !== '0.00' ? balance.overpaid : null
  const close = () => setDialog(null)

  const onDelete = async (payment: Payment) => {
    try {
      await remove.mutateAsync(payment.id)
      setNotice('Payment deleted. The outstanding balance has been updated.')
      close()
    } catch {
      // error shown in the dialog
    }
  }

  return (
    <section className="card card-wide" aria-labelledby="payments-heading">
      <div className="section-header">
        <h2 id="payments-heading">Payments</h2>
        <span className="section-actions">
          {payments.length > 0 && (
            <button type="button" className="btn-link small" onClick={onExport} disabled={exporting}>
              {exporting ? 'Exporting…' : 'Export payments'}
            </button>
          )}
          {!readOnly && (
            <button
              type="button"
              className="btn-primary"
              onClick={() => {
                setNotice(null)
                setDialog({ kind: 'add' })
              }}
            >
              Add payment
            </button>
          )}
        </span>
      </div>
      {exportError && <Toast message={exportError} onDismiss={dismissExportError} />}

      {notice && (
        <p className={notice.startsWith('Saved, but') ? 'warning-banner' : 'info-banner'} role="status">
          {notice}
        </p>
      )}

      {isPending ? (
        <p className="muted">Loading payments…</p>
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : payments.length === 0 ? (
        <p className="empty-state">No payments recorded yet</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Method</th>
                <th className="hide-sm">Reference</th>
                <th className="num">Amount</th>
                <th aria-label="Actions" />
              </tr>
            </thead>
            <tbody>
              {payments.map((p) => (
                <tr key={p.id}>
                  <td>{formatDate(p.payment_date)}</td>
                  <td>
                    {PAYMENT_METHOD_LABELS[p.method]}
                    {p.documents.length > 0 && (
                      <a className="receipt-link small" href={p.documents[0].file_url} target="_blank" rel="noreferrer">
                        Receipt
                      </a>
                    )}
                  </td>
                  <td className="hide-sm">
                    {p.reference || <span className="muted">—</span>}
                    {p.notes && <div className="muted small">{p.notes}</div>}
                  </td>
                  <td className="num">
                    {formatAmount(p.amount, invoice.currency)}
                    {p.is_overpayment_confirmed && (
                      <div className="small field-warning" title="Confirmed overpayment">
                        overpayment
                      </div>
                    )}
                  </td>
                  <td className="row-actions">
                    {!readOnly && (
                      <>
                        <button
                          type="button"
                          className="btn-link"
                          onClick={() => setDialog({ kind: 'edit', payment: p })}
                        >
                          Edit
                        </button>
                        <button
                          type="button"
                          className="btn-link danger"
                          onClick={() => {
                            remove.reset()
                            setDialog({ kind: 'delete', payment: p })
                          }}
                        >
                          Delete
                        </button>
                      </>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {balance && (
        <dl className="balance-summary">
          <div>
            <dt>Total</dt>
            <dd>{formatAmount(invoice.total, invoice.currency)}</dd>
          </div>
          <div>
            <dt>Total paid</dt>
            <dd>{formatAmount(balance.amount_paid, invoice.currency)}</dd>
          </div>
          <div>
            <dt>Outstanding</dt>
            <dd className="balance-outstanding">{formatAmount(balance.outstanding, invoice.currency)}</dd>
          </div>
          {overpaid && (
            <div className="balance-overpaid">
              <dt>Overpaid</dt>
              <dd>{formatAmount(overpaid, invoice.currency)}</dd>
            </div>
          )}
        </dl>
      )}

      {(dialog?.kind === 'add' || dialog?.kind === 'edit') && (
        <Modal title={dialog.kind === 'add' ? 'Add payment' : 'Edit payment'} onClose={close}>
          <PaymentForm
            invoiceId={invoice.id}
            payment={dialog.kind === 'edit' ? dialog.payment : undefined}
            existing={payments}
            defaultAmount={
              dialog.kind === 'add' && balance?.outstanding && balance.outstanding !== '0.00'
                ? balance.outstanding
                : undefined
            }
            onCancel={close}
            onSaved={(result) => {
              setNotice(
                result.warning === 'duplicate_payment'
                  ? 'Saved, but a payment with this amount and date already exists for this invoice.'
                  : dialog.kind === 'add'
                    ? 'Payment recorded.'
                    : 'Payment updated.',
              )
              close()
            }}
          />
        </Modal>
      )}

      {dialog?.kind === 'delete' && (
        <Modal title="Delete payment" onClose={close} closeDisabled={remove.isPending}>
          <p>
            Delete this payment of{' '}
            <strong>{formatAmount(dialog.payment.amount, invoice.currency)}</strong> on{' '}
            {formatDate(dialog.payment.payment_date)}? The outstanding balance will be updated.
          </p>
          {remove.error && <p className="form-error">{errorMessage(remove.error)}</p>}
          <div className="form-actions">
            <button type="button" className="btn-secondary" onClick={close} disabled={remove.isPending}>
              Cancel
            </button>
            <button
              type="button"
              className="btn-danger"
              onClick={() => onDelete(dialog.payment)}
              disabled={remove.isPending}
            >
              {remove.isPending && <span className="spinner" aria-hidden="true" />}
              Delete payment
            </button>
          </div>
        </Modal>
      )}
    </section>
  )
}
