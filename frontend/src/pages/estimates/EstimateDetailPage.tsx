import { useCallback, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { downloadEstimatePdf } from '../../api/estimates'
import { errorMessage } from '../../api/client'
import { Modal } from '../../components/shared/Modal'
import { Toast } from '../../components/shared/Toast'
import {
  useConvertEstimate,
  useDeleteEstimate,
  useEstimate,
  useMarkEstimate,
  useMarkEstimateSent,
  useSendEstimateEmail,
} from '../../hooks/useEstimates'
import { formatDate } from '../../utils/dates'
import { EstimateLinesTable, EstimateStatusBadge } from './components'
import { CAN } from './labels'

function Field({ label, value }: { label: string; value: ReactNode }) {
  const empty = value === null || value === undefined || value === '' || value === '—'
  return (
    <div className="dl-row">
      <dt>{label}</dt>
      <dd className={empty ? 'muted' : undefined}>{empty ? '—' : value}</dd>
    </div>
  )
}

function formatTimestamp(iso: string | null): string | null {
  return iso ? new Date(iso).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : null
}

export default function EstimateDetailPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data: estimate, isPending, isError, error } = useEstimate(id)
  const send = useMarkEstimateSent()
  const mark = useMarkEstimate()
  const convert = useConvertEstimate()
  const remove = useDeleteEstimate()
  const sendEmail = useSendEstimateEmail()
  const [confirm, setConfirm] = useState<'convert' | 'delete' | 'email' | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)
  const dismissToast = useCallback(() => setToast(null), [])

  if (isPending) return <p className="muted">Loading…</p>
  if (isError) return <p className="form-error">{errorMessage(error)}</p>

  const status = estimate.status
  const shareLink = estimate.share_url ? `${window.location.origin}${estimate.share_url}` : null
  const busy = send.isPending || mark.isPending || convert.isPending || remove.isPending || sendEmail.isPending
  const partyEmail = estimate.party?.email?.trim() ?? ''
  const canEmail = status === 'draft' || status === 'sent' || status === 'accepted'

  const run = async (work: () => Promise<unknown>, success?: string) => {
    setActionError(null)
    try {
      await work()
      if (success) setToast(success)
    } catch (err) {
      setActionError(errorMessage(err))
    }
  }

  const copyLink = async () => {
    if (!shareLink) return
    try {
      await navigator.clipboard.writeText(shareLink)
      setToast('Share link copied to the clipboard.')
    } catch {
      setActionError(`Couldn't copy automatically. The link is: ${shareLink}`)
    }
  }

  const doConvert = () =>
    run(async () => {
      const invoice = await convert.mutateAsync(estimate.id)
      navigate(`/invoices/${invoice.invoice_id}`)
    })

  const doDelete = () =>
    run(async () => {
      await remove.mutateAsync(estimate.id)
      navigate('/estimates', { replace: true })
    })

  return (
    <>
      <div className="page-header">
        <div>
          <Link to="/estimates" className="muted small">
            ← All estimates
          </Link>
          <h1>
            Estimate {estimate.estimate_number} <EstimateStatusBadge status={status} large />
          </h1>
        </div>
        <div className="actions">
          {CAN.edit(status) && (
            <Link to={`/estimates/${estimate.id}/edit`} className="btn-secondary">
              {status === 'expired' ? 'Edit (back to draft)' : 'Edit'}
            </Link>
          )}
          {CAN.send(status) && (
            <button
              type="button"
              className="btn-primary"
              disabled={busy}
              onClick={() => run(() => send.mutateAsync(estimate.id), 'Estimate marked as sent. Share the link with your customer.')}
            >
              Send
            </button>
          )}
          {canEmail && (
            <span title={partyEmail ? undefined : 'Add an email to this party first'}>
              <button
                type="button"
                className="btn-secondary"
                disabled={busy || !partyEmail}
                onClick={() => {
                  sendEmail.reset()
                  setConfirm('email')
                }}
              >
                Send by Email
              </button>
            </span>
          )}
          {CAN.accept(status) && (
            <button
              type="button"
              className="btn-secondary"
              disabled={busy}
              onClick={() => run(() => mark.mutateAsync({ id: estimate.id, outcome: 'accepted' }), 'Marked as accepted.')}
            >
              Mark Accepted
            </button>
          )}
          {CAN.reject(status) && (
            <button
              type="button"
              className="btn-secondary"
              disabled={busy}
              onClick={() => run(() => mark.mutateAsync({ id: estimate.id, outcome: 'rejected' }), 'Marked as rejected.')}
            >
              Mark Rejected
            </button>
          )}
          {CAN.convert(status) && (
            <button type="button" className="btn-primary" disabled={busy} onClick={() => setConfirm('convert')}>
              Convert to Invoice
            </button>
          )}
          {status === 'converted' && estimate.converted_invoice && (
            <Link to={`/invoices/${estimate.converted_invoice.id}`} className="btn-primary">
              View Invoice
            </Link>
          )}
          <button
            type="button"
            className="btn-secondary"
            disabled={busy}
            onClick={() => run(() => downloadEstimatePdf(estimate.id, estimate.estimate_number))}
          >
            Download PDF
          </button>
          {CAN.delete(status) && (
            <button type="button" className="btn-delete" disabled={busy} onClick={() => setConfirm('delete')}>
              Delete
            </button>
          )}
        </div>
      </div>

      {actionError && (
        <p className="form-error" role="alert">
          {actionError}
        </p>
      )}

      {status === 'sent' && shareLink && (
        <div className="share-box">
          <span>
            <strong>Share link</strong> — your customer can view, accept or decline here (valid 30 days).
          </span>
          <input readOnly value={shareLink} aria-label="Share link" onFocus={(e) => e.target.select()} />
          <button type="button" className="btn-secondary btn-small" onClick={copyLink}>
            Copy Share Link
          </button>
        </div>
      )}
      {status === 'expired' && (
        <p className="warning-banner" role="status">
          This estimate expired on {formatDate(estimate.valid_until)}. Edit it to set a new date (it returns to
          draft).
        </p>
      )}
      {status === 'converted' && estimate.converted_invoice && (
        <p className="info-banner" role="status">
          Converted to invoice{' '}
          <Link to={`/invoices/${estimate.converted_invoice.id}`}>
            {estimate.converted_invoice.invoice_number ?? 'view invoice'}
          </Link>
          .
        </p>
      )}

      <div className="detail-grid">
        <section className="card">
          <h2>Details</h2>
          <dl className="dl">
            <Field
              label="Party"
              value={estimate.party ? <Link to={`/parties/${estimate.party.id}`}>{estimate.party.display_name}</Link> : null}
            />
            <Field label="Estimate date" value={formatDate(estimate.estimate_date)} />
            <Field label="Valid until" value={formatDate(estimate.valid_until)} />
            <Field label="Currency" value={estimate.currency} />
          </dl>
        </section>
        <section className="card">
          <h2>History</h2>
          <dl className="dl">
            <Field label="Created" value={formatTimestamp(estimate.created_at)} />
            <Field label="Sent" value={formatTimestamp(estimate.sent_at)} />
            <Field label="Accepted" value={formatTimestamp(estimate.accepted_at)} />
            <Field label="Rejected" value={formatTimestamp(estimate.rejected_at)} />
          </dl>
        </section>

        <section className="card card-wide">
          <h2>Line items</h2>
          <EstimateLinesTable lines={estimate.line_items} currency={estimate.currency} totals={estimate} />
        </section>

        {(estimate.notes || estimate.terms) && (
          <section className="card card-wide">
            {estimate.notes && (
              <>
                <h2>Notes</h2>
                <p className="pre-wrap">{estimate.notes}</p>
              </>
            )}
            {estimate.terms && (
              <>
                <h2>Terms &amp; conditions</h2>
                <p className="pre-wrap">{estimate.terms}</p>
              </>
            )}
          </section>
        )}
      </div>

      {confirm === 'convert' && (
        <Modal title="Convert to Invoice?" onClose={() => setConfirm(null)} closeDisabled={busy}>
          <p>
            This creates a confirmed receivable invoice dated today from this estimate's line items. The estimate
            can't be edited afterwards.
          </p>
          {!estimate.party && <p className="form-error">Choose a party for this estimate first (Edit).</p>}
          <div className="form-actions">
            <button type="button" className="btn-secondary" onClick={() => setConfirm(null)} disabled={busy}>
              Cancel
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={busy || !estimate.party}
              onClick={() => {
                setConfirm(null)
                void doConvert()
              }}
            >
              Convert
            </button>
          </div>
        </Modal>
      )}
      {confirm === 'email' && (
        <Modal title="Send estimate by email?" onClose={() => setConfirm(null)} closeDisabled={busy}>
          <p>
            Send estimate {estimate.estimate_number} to <strong>{partyEmail}</strong>? They'll get a link to view,
            accept or decline it (valid for 30 days).
            {status === 'draft' && ' The estimate will be marked as sent.'}
          </p>
          {sendEmail.error && (
            <p className="form-error" role="alert">
              {errorMessage(sendEmail.error)}
            </p>
          )}
          <div className="form-actions">
            <button type="button" className="btn-secondary" onClick={() => setConfirm(null)} disabled={busy}>
              Cancel
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={busy}
              onClick={async () => {
                try {
                  const result = await sendEmail.mutateAsync(estimate.id)
                  setConfirm(null)
                  setToast(`Estimate sent to ${result.sent_to}`)
                } catch {
                  /* shown in the dialog */
                }
              }}
            >
              {sendEmail.isPending ? 'Sending…' : 'Send'}
            </button>
          </div>
        </Modal>
      )}
      {confirm === 'delete' && (
        <Modal title="Delete Estimate?" onClose={() => setConfirm(null)} closeDisabled={busy}>
          <p>Delete estimate {estimate.estimate_number}? This cannot be undone.</p>
          <div className="form-actions">
            <button type="button" className="btn-secondary" onClick={() => setConfirm(null)} disabled={busy}>
              Cancel
            </button>
            <button
              type="button"
              className="btn-delete"
              disabled={busy}
              onClick={() => {
                setConfirm(null)
                void doDelete()
              }}
            >
              Delete
            </button>
          </div>
        </Modal>
      )}
      {toast && <Toast message={toast} tone="success" onDismiss={dismissToast} />}
    </>
  )
}
