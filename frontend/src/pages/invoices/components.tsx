import type { InvoiceDirection, InvoiceDocument, PaymentStatus, TimingStatus } from '../../types/api'
import { DIRECTION_LABELS, PAYMENT_STATUS_LABELS, TIMING_STATUS_LABELS } from './format'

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
