import { useCallback, useState } from 'react'
import { errorMessage } from '../../api/client'
import { Modal } from '../../components/shared/Modal'
import { Toast } from '../../components/shared/Toast'
import { useInvoiceEmailLog, useSendInvoice } from '../../hooks/useInvoices'
import type { Invoice } from '../../types/api'

const REMINDER_LABELS = { due_soon: 'Reminder (due soon)', due_today: 'Reminder (due today)', overdue: 'Reminder (overdue)' }

function formatTimestamp(iso: string): string {
  return new Date(iso).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
}

/** "Send Invoice" button + confirmation; only for confirmed, non-archived invoices. */
export function SendInvoiceButton({ invoice }: { invoice: Invoice }) {
  const send = useSendInvoice(invoice.id)
  const [confirming, setConfirming] = useState(false)
  const [toast, setToast] = useState<string | null>(null)
  const dismiss = useCallback(() => setToast(null), [])
  const email = invoice.party?.email?.trim() ?? ''

  if (invoice.review_status !== 'confirmed' || invoice.is_archived) return null

  return (
    <>
      <span title={email ? undefined : 'Add an email to this party first'}>
        <button
          type="button"
          className="btn-secondary"
          disabled={!email || send.isPending}
          onClick={() => {
            send.reset()
            setConfirming(true)
          }}
        >
          {invoice.email_sent_at ? 'Send Again' : 'Send Invoice'}
        </button>
      </span>
      {confirming && (
        <Modal title="Send invoice?" onClose={() => setConfirming(false)} closeDisabled={send.isPending}>
          <p>
            Send invoice {invoice.invoice_number ?? ''} to <strong>{email}</strong>? They'll get a link to view it
            online (valid for 30 days).
          </p>
          {send.error && (
            <p className="form-error" role="alert">
              {errorMessage(send.error)}
            </p>
          )}
          <div className="form-actions">
            <button type="button" className="btn-secondary" onClick={() => setConfirming(false)} disabled={send.isPending}>
              Cancel
            </button>
            <button
              type="button"
              className="btn-primary"
              disabled={send.isPending}
              onClick={async () => {
                try {
                  const result = await send.mutateAsync()
                  setConfirming(false)
                  setToast(`Invoice sent to ${result.sent_to}`)
                } catch {
                  /* shown in the dialog */
                }
              }}
            >
              {send.isPending ? 'Sending…' : 'Send'}
            </button>
          </div>
        </Modal>
      )}
      {toast && <Toast message={toast} tone="success" onDismiss={dismiss} />}
    </>
  )
}

/** Emails sent for this invoice: manual sends and automated reminders. */
export function EmailHistory({ invoice }: { invoice: Invoice }) {
  const { data: entries, isPending, isError, error } = useInvoiceEmailLog(invoice.id)
  return (
    <section className="card card-wide" aria-labelledby="email-history-heading">
      <h2 id="email-history-heading">Email History</h2>
      {isPending ? (
        <p className="muted">Loading…</p>
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : entries.length === 0 ? (
        <p className="muted">
          Not emailed yet.
          {!invoice.party?.email && ' Add an email to this party to send invoices directly.'}
        </p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Sent</th>
                <th scope="col">To</th>
                <th scope="col">Type</th>
                <th scope="col">By</th>
              </tr>
            </thead>
            <tbody>
              {entries.map((entry, index) => (
                <tr key={`${entry.created_at}-${index}`}>
                  <td className="nowrap">{formatTimestamp(entry.created_at)}</td>
                  <td>{entry.to ?? '—'}</td>
                  <td>
                    {entry.kind === 'invoice'
                      ? 'Invoice'
                      : REMINDER_LABELS[entry.reminder_type ?? 'due_soon'] ?? 'Reminder'}
                  </td>
                  <td>{entry.actor_name}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
