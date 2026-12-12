import axios from 'axios'
import { useParams } from 'react-router-dom'
import { errorCode, errorMessage } from '../../api/client'
import { usePortalInvoice } from '../../hooks/useInvoices'
import { formatDate } from '../../utils/dates'
import { EstimateLinesTable } from '../estimates/components'
import { PortalBrand, PortalContactFooter, PortalStatusBadge } from '../portal/components'
import { formatAmount, PAYMENT_METHOD_LABELS } from './format'
import { PayNowButton } from './PayNowButton'
import { PageSkeleton } from '../../components/ui/Skeleton'

/** /invoice-portal/:token — public, read-only view of one invoice (no app shell). */
export default function InvoicePortalPage() {
  const { token = '' } = useParams()
  const { data, isPending, isError, error } = usePortalInvoice(token)

  if (isPending) {
    return (
      <main className="portal-page">
        <PageSkeleton variant="form" />
      </main>
    )
  }
  if (isError) {
    const gone = axios.isAxiosError(error) && error.response?.status === 410
    return (
      <main className="portal-page">
        <div className="portal-card">
          <h1>{gone ? (errorCode(error) === 'link_expired' ? 'Link expired' : 'Link not valid') : 'Something went wrong'}</h1>
          <p>{errorMessage(error)}</p>
        </div>
      </main>
    )
  }

  const { invoice, workspace } = data
  const money = (amount: string | null) => formatAmount(amount, invoice.currency)
  const paid = invoice.payment_status === 'paid'
  const outstanding = invoice.outstanding && invoice.outstanding !== '0.00' ? invoice.outstanding : null
  const overdue = !paid && invoice.timing_status === 'overdue'
  const hasLines = invoice.line_items.length > 0
  // Pay Now shows whenever something is still due; with online payment off it only
  // explains how else to pay (razorpay_enabled comes from the portal API).
  const canPayOnline = !paid && outstanding !== null

  return (
    <main className="portal-page">
      <article className="portal-card">
        <header className="portal-header">
          <PortalBrand workspace={workspace} />
          <p className="portal-doc-label">Invoice</p>
        </header>

        <section className="portal-summary" aria-label="Invoice summary">
          <div className="portal-summary-main">
            <div className="portal-summary-title">
              <h1>{invoice.invoice_number ? `Invoice ${invoice.invoice_number}` : 'Invoice'}</h1>
              <PortalStatusBadge paymentStatus={invoice.payment_status} timingStatus={invoice.timing_status} large />
            </div>
            <dl className="portal-facts">
              <div>
                <dt>Invoice date</dt>
                <dd>{formatDate(invoice.invoice_date)}</dd>
              </div>
              <div>
                <dt>Due date</dt>
                <dd>{formatDate(invoice.due_date)}</dd>
              </div>
              {invoice.party_name && (
                <div>
                  <dt>Billed to</dt>
                  <dd>{invoice.party_name}</dd>
                </div>
              )}
            </dl>
          </div>
          <div className="portal-amounts">
            <div>
              <span className="muted small">Total</span>
              <strong className="portal-total">{money(invoice.total)}</strong>
            </div>
            {paid ? (
              <p className="portal-banner portal-banner-success" role="status">
                Paid in Full. Thank you!
              </p>
            ) : (
              outstanding && (
                <div className={`amount-due${overdue ? ' amount-due-overdue' : ' amount-due-pending'}`} role="status">
                  <span>Outstanding</span>
                  <strong>{money(outstanding)}</strong>
                  {overdue && invoice.days_overdue ? (
                    <span className="small">
                      Overdue by {invoice.days_overdue} day{invoice.days_overdue === 1 ? '' : 's'}
                    </span>
                  ) : (
                    invoice.due_date && <span className="small">Due {formatDate(invoice.due_date)}</span>
                  )}
                </div>
              )
            )}
          </div>
        </section>

        {hasLines ? (
          <section aria-labelledby="portal-lines">
            <h2 id="portal-lines">Items</h2>
            <EstimateLinesTable
              lines={invoice.line_items}
              currency={invoice.currency}
              totals={{
                subtotal: invoice.subtotal ?? '0.00',
                discount: invoice.discount ?? '0.00',
                tax_amount: invoice.tax_amount ?? '0.00',
                total: invoice.total ?? '0.00',
              }}
            />
          </section>
        ) : (
          <dl className="portal-facts portal-amount-list">
            <div>
              <dt>Subtotal</dt>
              <dd>{money(invoice.subtotal)}</dd>
            </div>
            <div>
              <dt>Tax</dt>
              <dd>{money(invoice.tax_amount)}</dd>
            </div>
            <div>
              <dt>Total</dt>
              <dd>{money(invoice.total)}</dd>
            </div>
          </dl>
        )}

        {invoice.payments.length > 0 && (
          <section aria-labelledby="portal-payments">
            <h2 id="portal-payments">Payment history</h2>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Date</th>
                    <th scope="col">Method</th>
                    <th scope="col" className="num">
                      Amount
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {invoice.payments.map((payment, index) => (
                    <tr key={index}>
                      <td>{formatDate(payment.payment_date)}</td>
                      <td>{PAYMENT_METHOD_LABELS[payment.method] ?? payment.method}</td>
                      <td className="num">{money(payment.amount)}</td>
                    </tr>
                  ))}
                </tbody>
                <tfoot className="totals-foot">
                  <tr className="grand-total-row">
                    <th scope="row" colSpan={2} className="num">
                      Total paid so far
                    </th>
                    <td className="num">{money(invoice.amount_paid)}</td>
                  </tr>
                </tfoot>
              </table>
            </div>
          </section>
        )}

        {invoice.notes && (
          <section>
            <h2>Notes</h2>
            <p className="pre-wrap">{invoice.notes}</p>
          </section>
        )}

        <div className="form-actions">
          {canPayOnline && (
            <PayNowButton
              token={token}
              workspaceName={workspace.name}
              invoiceNumber={invoice.invoice_number}
              razorpayEnabled={data.razorpay_enabled}
            />
          )}
          <a className={canPayOnline ? 'btn-secondary' : 'btn-primary'} href={invoice.pdf_url}>
            Download PDF
          </a>
        </div>

        <PortalContactFooter workspace={workspace} />
      </article>
      <p className="portal-footer muted small">Sent with InvoiceFlow</p>
    </main>
  )
}
