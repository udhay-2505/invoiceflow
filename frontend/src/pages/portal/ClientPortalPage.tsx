import axios from 'axios'
import { Link, useParams } from 'react-router-dom'
import { errorCode, errorMessage } from '../../api/client'
import { useClientPortal } from '../../hooks/useParties'
import { formatDate } from '../../utils/dates'
import { formatAmount } from '../invoices/format'
import { PortalBrand, PortalContactFooter, PortalStatusBadge } from './components'
import { PageSkeleton } from '../../components/ui/Skeleton'

/** /client-portal/:token — every invoice the sender issued to this client (no app shell). */
export default function ClientPortalPage() {
  const { token = '' } = useParams()
  const { data, isPending, isError, error } = useClientPortal(token)

  if (isPending) {
    return (
      <main className="portal-page">
        <PageSkeleton variant="table" />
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

  const { workspace, summary, invoices } = data
  const currency = invoices[0]?.currency ?? 'INR'
  const money = (amount: string, cur = currency) => formatAmount(amount, cur)

  return (
    <main className="portal-page">
      <article className="portal-card">
        <header className="portal-header">
          <PortalBrand workspace={workspace} />
          <p className="portal-doc-label">Client portal</p>
        </header>

        <h1 className="portal-welcome">Welcome, {data.party_name}</h1>

        <section className="portal-stats" aria-label="Account summary">
          <div className="portal-stat">
            <span>Total invoiced</span>
            <strong>{money(summary.total_invoiced)}</strong>
          </div>
          <div className="portal-stat">
            <span>Total paid</span>
            <strong>{money(summary.total_paid)}</strong>
          </div>
          <div className={`portal-stat${summary.outstanding !== '0.00' ? ' portal-stat-due' : ''}`}>
            <span>Outstanding</span>
            <strong>{money(summary.outstanding)}</strong>
          </div>
          <div className={`portal-stat${summary.overdue_count ? ' portal-stat-overdue' : ''}`}>
            <span>Overdue</span>
            <strong>
              {summary.overdue_count} invoice{summary.overdue_count === 1 ? '' : 's'}
            </strong>
          </div>
        </section>

        <section aria-labelledby="portal-invoices">
          <h2 id="portal-invoices">Your invoices</h2>
          {invoices.length === 0 ? (
            <p className="muted">No invoices yet.</p>
          ) : (
            <>
            {/* Phones: one card per invoice (a wide table would hide Status / View). */}
            <ul className="portal-invoice-cards">
              {invoices.map((invoice, index) => (
                <li key={`${invoice.invoice_number}-${index}`}>
                  <Link to={invoice.portal_url} className="portal-invoice-card">
                    <span className="portal-invoice-card-top">
                      <strong>{invoice.invoice_number ?? 'Invoice'}</strong>
                      <PortalStatusBadge paymentStatus={invoice.payment_status} timingStatus={invoice.timing_status} />
                    </span>
                    <span className="muted small">
                      {formatDate(invoice.invoice_date)}
                      {invoice.due_date && ` · Due ${formatDate(invoice.due_date)}`}
                    </span>
                    <span className="portal-invoice-card-amounts">
                      <span>{money(invoice.total, invoice.currency)}</span>
                      {invoice.outstanding !== '0.00' && (
                        <span className="portal-invoice-card-due">
                          {money(invoice.outstanding, invoice.currency)} due
                        </span>
                      )}
                    </span>
                    <span className="portal-invoice-card-view">View invoice →</span>
                  </Link>
                </li>
              ))}
            </ul>
            <div className="table-wrap portal-invoices-wrap">
              <table className="table portal-invoices">
                <thead>
                  <tr>
                    <th scope="col">Invoice</th>
                    <th scope="col">Date</th>
                    <th scope="col" className="hide-sm">
                      Due
                    </th>
                    <th scope="col" className="num">
                      Amount
                    </th>
                    <th scope="col" className="num">
                      Outstanding
                    </th>
                    <th scope="col">Status</th>
                    <th scope="col">
                      <span className="sr-only">View</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {invoices.map((invoice, index) => (
                    <tr key={`${invoice.invoice_number}-${index}`}>
                      <td>{invoice.invoice_number ?? '—'}</td>
                      <td className="nowrap">{formatDate(invoice.invoice_date)}</td>
                      <td className="nowrap hide-sm">{formatDate(invoice.due_date)}</td>
                      <td className="num">{money(invoice.total, invoice.currency)}</td>
                      <td className="num">
                        {invoice.outstanding === '0.00' ? (
                          <span className="muted">—</span>
                        ) : (
                          money(invoice.outstanding, invoice.currency)
                        )}
                      </td>
                      <td>
                        <PortalStatusBadge paymentStatus={invoice.payment_status} timingStatus={invoice.timing_status} />
                      </td>
                      <td>
                        <Link to={invoice.portal_url} aria-label={`View invoice ${invoice.invoice_number ?? ''}`}>
                          View
                        </Link>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            </>
          )}
        </section>

        <PortalContactFooter workspace={workspace} />
      </article>
      <p className="portal-footer muted small">Powered by InvoiceFlow</p>
    </main>
  )
}
