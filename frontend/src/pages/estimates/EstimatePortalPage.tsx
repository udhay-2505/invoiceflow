import axios from 'axios'
import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { errorCode, errorMessage } from '../../api/client'
import { usePortalEstimate, useRespondToEstimate } from '../../hooks/useEstimates'
import { formatDate } from '../../utils/dates'
import { EstimateLinesTable, EstimateStatusBadge } from './components'
import { PageSkeleton } from '../../components/ui/Skeleton'

const BANNERS = {
  accepted: { tone: 'success', text: 'You have accepted this estimate. Thank you!' },
  rejected: { tone: 'danger', text: 'You have declined this estimate.' },
  converted: { tone: 'info', text: 'This estimate has been converted to an invoice.' },
  expired: { tone: 'warning', text: 'This estimate has expired. Contact the sender for an updated quote.' },
} as const

/** /estimate-portal/:token — public, read-only view of one estimate (no login, no app shell). */
export default function EstimatePortalPage() {
  const { token = '' } = useParams()
  const { data: estimate, isPending, isError, error } = usePortalEstimate(token)
  const respond = useRespondToEstimate(token)
  const [message, setMessage] = useState('')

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

  const { business } = estimate
  const canRespond = estimate.status === 'sent' || estimate.status === 'draft'
  const banner = estimate.status in BANNERS ? BANNERS[estimate.status as keyof typeof BANNERS] : null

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
            <h1>Estimate</h1>
            <EstimateStatusBadge status={estimate.status} large />
            <dl>
              <div>
                <dt>Estimate #</dt>
                <dd>{estimate.estimate_number}</dd>
              </div>
              <div>
                <dt>Date</dt>
                <dd>{formatDate(estimate.estimate_date)}</dd>
              </div>
              {estimate.valid_until && (
                <div>
                  <dt>Valid until</dt>
                  <dd>{formatDate(estimate.valid_until)}</dd>
                </div>
              )}
              {estimate.party_name && (
                <div>
                  <dt>Prepared for</dt>
                  <dd>{estimate.party_name}</dd>
                </div>
              )}
            </dl>
          </div>
        </header>

        {banner && (
          <p className={`portal-banner portal-banner-${banner.tone}`} role="status">
            {banner.text}
          </p>
        )}

        <EstimateLinesTable lines={estimate.line_items} currency={estimate.currency} totals={estimate} />

        {estimate.notes && (
          <section>
            <h2>Notes</h2>
            <p className="pre-wrap">{estimate.notes}</p>
          </section>
        )}
        {estimate.terms && (
          <section>
            <h2>Terms &amp; conditions</h2>
            <p className="pre-wrap">{estimate.terms}</p>
          </section>
        )}

        {canRespond && (
          <section className="portal-respond" aria-labelledby="respond-heading">
            <h2 id="respond-heading">Your response</h2>
            <label className="field">
              <span>Message (optional)</span>
              <textarea
                rows={2}
                maxLength={1000}
                value={message}
                onChange={(e) => setMessage(e.target.value)}
                placeholder="Anything the sender should know?"
              />
            </label>
            {respond.error && (
              <p className="form-error" role="alert">
                {errorMessage(respond.error)}
              </p>
            )}
            <div className="form-actions">
              <button
                type="button"
                className="btn-secondary"
                disabled={respond.isPending}
                onClick={() => respond.mutate({ action: 'reject', message: message.trim() })}
              >
                Decline
              </button>
              <button
                type="button"
                className="btn-primary"
                disabled={respond.isPending}
                onClick={() => respond.mutate({ action: 'accept', message: message.trim() })}
              >
                {respond.isPending ? 'Sending…' : 'Accept estimate'}
              </button>
            </div>
          </section>
        )}
      </article>
      <p className="portal-footer muted small">Sent with InvoiceFlow</p>
    </main>
  )
}
