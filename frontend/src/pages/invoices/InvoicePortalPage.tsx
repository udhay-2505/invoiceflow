import axios from 'axios'
import { useParams } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { usePortalInvoice } from '../../hooks/useInvoices'
import { formatDate } from '../../utils/dates'
import { EstimateLinesTable } from '../estimates/components'
import { formatAmount, PAYMENT_STATUS_LABELS } from './format'

/** /invoice-portal/:token — public, read-only view of an emailed invoice (no app shell). */
export default function InvoicePortalPage() {
  const { token = '' } = useParams()
  const { data: invoice, isPending, isError, error } = usePortalInvoice(token)

  if (isPending) {
    return (
      <main className="portal-page">
        <p className="muted">Loading…</p>
      </main>
    )
  }
  if (isError) {
    const gone = axios.isAxiosError(error) && error.response?.status === 410
    return (
      <main className="portal-page">
        <div className="portal-card">
          <h1>{gone ? 'Link expired' : 'Something went wrong'}</h1>
          <p>{gone ? 'This link has expired. Ask the sender for a new one.' : errorMessage(error)}</p>
        </div>
      </main>
    )
  }

  const { business } = invoice
  const money = (amount: string | null) => formatAmount(amount, invoice.currency)
  const paid = invoice.payment_status === 'paid'
  const outstanding = invoice.outstanding && invoice.outstanding !== '0.00' ? invoice.outstanding : null
  const statusLabel = invoice.payment_status ? PAYMENT_STATUS_LABELS[invoice.payment_status] : null
  const overdue = invoice.timing_status === 'overdue' && !paid
  const lines = invoice.line_items.length
    ? invoice.line_items
    : [
        {
          description: invoice.notes || 'Invoice total',
          quantity: '1',
          unit_price: invoice.subtotal ?? invoice.total ?? '0.00',
          tax_rate_bps: 0,
          tax_amount: invoice.tax_amount ?? '0.00',
          discount_bps: 0,
          discount: invoice.discount ?? '0.00',
          line_total: invoice.total ?? '0.00',
          subtotal: invoice.subtotal ?? '0.00',
        },
      ]

  return (
    <main className="portal-page">
      <article className="portal-card">
        <header className="portal-header">
          <div>
            {business.logo_url && <img src={business.logo_url} alt="" className="portal-logo" />}
            <h2 className="portal-business">{business.legal_name || business.name}</h2>
            {business.address && <p className="muted small pre-wrap">{business.address}</p>}
            {business.gstin && <p className="muted small">GSTIN {business.gstin}</p>}
            {[business.phone, business.email, business.website].some(Boolean) && (
              <p className="muted small">{[business.phone, business.email, business.website].filter(Boolean).join(' · ')}</p>
            )}
          </div>
          <div className="portal-meta">
            <h1>Invoice</h1>
            {statusLabel && (
              <span className={`badge badge-large ${overdue ? 'status-overdue' : `status-${invoice.payment_status}`}`}>
                {overdue ? 'Overdue' : statusLabel}
              </span>
            )}
            <dl>
              <div>
                <dt>Invoice #</dt>
                <dd>{invoice.invoice_number ?? '—'}</dd>
              </div>
              <div>
                <dt>Date</dt>
                <dd>{formatDate(invoice.invoice_date)}</dd>
              </div>
              {invoice.due_date && (
                <div>
                  <dt>Due</dt>
                  <dd>{formatDate(invoice.due_date)}</dd>
                </div>
              )}
              {invoice.party_name && (
                <div>
                  <dt>Billed to</dt>
                  <dd>{invoice.party_name}</dd>
                </div>
              )}
            </dl>
          </div>
        </header>

        {paid ? (
          <p className="portal-banner portal-banner-success" role="status">
            Paid in Full. Thank you!
          </p>
        ) : (
          outstanding && (
            <div className={`amount-due${overdue ? ' amount-due-overdue' : ''}`} role="status">
              <span>Amount Due</span>
              <strong>{money(outstanding)}</strong>
              {invoice.due_date && (
                <span className="small">
                  {overdue && invoice.days_overdue
                    ? `Overdue by ${invoice.days_overdue} day${invoice.days_overdue === 1 ? '' : 's'}`
                    : `Due ${formatDate(invoice.due_date)}`}
                </span>
              )}
            </div>
          )
        )}

        <EstimateLinesTable
          lines={lines}
          currency={invoice.currency}
          totals={{
            subtotal: invoice.subtotal ?? '0.00',
            discount: invoice.discount ?? '0.00',
            tax_amount: invoice.tax_amount ?? '0.00',
            total: invoice.total ?? '0.00',
          }}
        />
        {invoice.amount_paid !== '0.00' && (
          <p className="muted small">
            Paid so far: {money(invoice.amount_paid)}
            {outstanding && ` · Remaining: ${money(outstanding)}`}
          </p>
        )}

        {invoice.notes && invoice.line_items.length > 0 && (
          <section>
            <h2>Notes</h2>
            <p className="pre-wrap">{invoice.notes}</p>
          </section>
        )}

        <div className="form-actions">
          <a className="btn-secondary" href={invoice.pdf_url}>
            Download PDF
          </a>
        </div>
      </article>
      <p className="portal-footer muted small">Sent with InvoiceFlow</p>
    </main>
  )
}
