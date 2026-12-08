import type {
  Invoice,
  InvoiceDirection,
  InvoiceDocument,
  PaymentStatus,
  TimingStatus,
} from '../../types/api'
import {
  DIRECTION_LABELS,
  DISPLAY_BADGE_LABELS,
  PAYMENT_STATUS_LABELS,
  TIMING_STATUS_LABELS,
} from './format'

export function DirectionBadge({ direction }: { direction: InvoiceDirection }) {
  return (
    <span
      className={`badge badge-direction-${direction}`}
      title={DIRECTION_LABELS[direction]}
    >
      {direction === 'incoming' ? 'IN' : 'OUT'}
    </span>
  )
}

export function PaymentStatusBadge({ status }: { status: PaymentStatus | null }) {
  if (!status) return <span className="muted">—</span>
  return <span className={`badge status-${status}`}>{PAYMENT_STATUS_LABELS[status]}</span>
}

/** The single most important status (paid > overdue > partially paid > unpaid), as the
 *  server's status engine ranks it; compact, soft colours for dense lists. */
export function DisplayStatusBadge({ badge }: { badge: Invoice['display_badge'] }) {
  if (!badge) return <span className="muted">—</span>
  return <span className={`status-pill status-pill-${badge}`}>{DISPLAY_BADGE_LABELS[badge]}</span>
}

export function TimingStatusBadge({ status }: { status: TimingStatus | null }) {
  // Paid invoices have no timing status (a paid invoice is never overdue).
  if (!status) return <span className="muted">—</span>
  return <span className={`badge status-${status}`}>{TIMING_STATUS_LABELS[status]}</span>
}

function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1_048_576) return `${(bytes / 1024).toFixed(0)} KB`
  return `${(bytes / 1_048_576).toFixed(1)} MB`
}

/** Inline preview (PDF in an iframe, images inline) plus a download link. */
export function DocumentViewer({ documents }: { documents: InvoiceDocument[] }) {
  if (documents.length === 0) return <p className="muted">No document attached.</p>
  return (
    <div className="doc-list">
      {documents.map((doc) => (
        <figure key={doc.id} className="doc-viewer">
          {doc.mime_type === 'application/pdf' ? (
            <iframe src={doc.file_url} title={doc.original_filename} className="doc-frame" />
          ) : (
            <img src={doc.file_url} alt={doc.original_filename} className="doc-image" />
          )}
          <figcaption>
            <span className="doc-name" title={doc.original_filename}>
              {doc.original_filename}
            </span>
            <span className="muted small">{formatSize(doc.size_bytes)}</span>
            <a className="btn-secondary btn-small" href={`${doc.file_url}?download=1`}>
              Download
            </a>
          </figcaption>
        </figure>
      ))}
    </div>
  )
}

/** Decimal string -> integer paise ("1,234.5" -> 123450); null if unparseable. */
function paiseOf(amount: string | null | undefined): number | null {
  const m = /^(\d+)(?:\.(\d{1,2}))?$/.exec((amount ?? '').replace(/,/g, '').trim())
  return m ? Number(m[1]) * 100 + Number((m[2] ?? '').padEnd(2, '0')) : null
}

/** Thin bar showing how much of the total is paid: green paid/overpaid (full width),
 *  yellow partially paid, grey (empty) unpaid. */
export function PaymentProgress({ invoice }: { invoice: Pick<Invoice, 'amount_paid' | 'total' | 'payment_status'> }) {
  const total = paiseOf(invoice.total)
  const paid = paiseOf(invoice.amount_paid) ?? 0
  if (!total || !invoice.payment_status) return null
  const percent = invoice.payment_status === 'paid' ? 100 : Math.min(100, Math.max(0, (paid / total) * 100))
  const label = `${Math.round(percent)}% paid`
  return (
    <div
      className={`pay-progress pay-progress-${invoice.payment_status}`}
      role="progressbar"
      aria-label="Paid"
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(percent)}
      aria-valuetext={label}
      title={label}
    >
      <span style={{ width: `${percent}%` }} />
    </div>
  )
}
