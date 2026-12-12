import { errorMessage } from '../../api/client'
import { useQueryClient } from '@tanstack/react-query'
import { downloadInvoicePdf } from '../../api/exports'
import { INVOICES_KEY, useInvoiceEmailLog, useSendInvoice } from '../../hooks/useInvoices'
import type { Invoice } from '../../types/api'
import { SendEmailButton } from './SendEmailButton'
import { PageSkeleton } from '../../components/ui/Skeleton'

const REMINDER_LABELS = { due_soon: 'Reminder (due soon)', due_today: 'Reminder (due today)', overdue: 'Reminder (overdue)' }

function formatTimestamp(iso: string): string {
  return new Date(iso).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
}

/** "Send Invoice" (backend email, PDF attached) for a confirmed, non-archived invoice. */
export function SendInvoiceButton({ invoice }: { invoice: Invoice }) {
  const send = useSendInvoice(invoice.id)
  const queryClient = useQueryClient()
  if (invoice.review_status !== 'confirmed' || invoice.is_archived) return null
  return (
    <SendEmailButton
      noun="Invoice"
      partyEmail={invoice.party?.email?.trim() ?? ''}
      alreadySent={Boolean(invoice.email_sent_at)}
      send={async () => {
        const result = await send.mutateAsync()
        // Show "Last emailed" right away (the refetch the mutation triggers confirms it).
        queryClient.setQueryData<Invoice>([...INVOICES_KEY, 'detail', invoice.id], (old) =>
          old ? { ...old, email_sent_at: result.sent_at } : old,
        )
        return result
      }}
      downloadPdf={() => downloadInvoicePdf(invoice.id)}
    />
  )
}

/** Emails sent for this invoice: manual sends and automated reminders. */
export function EmailHistory({ invoice }: { invoice: Invoice }) {
  const { data: entries, isPending, isError, error } = useInvoiceEmailLog(invoice.id)
  return (
    <section className="card card-wide" aria-labelledby="email-history-heading">
      <h2 id="email-history-heading">Email history</h2>
      {isPending ? (
        <PageSkeleton variant="lines" />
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
