import type { PaymentStatus, PortalWorkspace, TimingStatus } from '../../types/api'

/** Sender logo + name (no app shell on public pages). */
export function PortalBrand({ workspace }: { workspace: PortalWorkspace }) {
  return (
    <div className="portal-brand">
      {workspace.logo_url && <img src={workspace.logo_url} alt="" className="portal-logo" />}
      <div>
        <h2 className="portal-business">{workspace.legal_name || workspace.name}</h2>
        {workspace.address && <p className="muted small">{workspace.address}</p>}
        {workspace.gstin && <p className="muted small">GSTIN {workspace.gstin}</p>}
      </div>
    </div>
  )
}

/** Paid / Partially Paid / Unpaid, or Overdue when past due and not paid. Colour + text. */
export function PortalStatusBadge({
  paymentStatus,
  timingStatus,
  large = false,
}: {
  paymentStatus: PaymentStatus | null
  timingStatus: TimingStatus | null
  large?: boolean
}) {
  if (!paymentStatus) return null
  const overdue = paymentStatus !== 'paid' && timingStatus === 'overdue'
  const label = overdue
    ? 'Overdue'
    : paymentStatus === 'paid'
      ? 'Paid'
      : paymentStatus === 'partially_paid'
        ? 'Partially Paid'
        : 'Unpaid'
  return (
    <span className={`badge${large ? ' badge-large' : ''} ${overdue ? 'status-overdue' : `status-${paymentStatus}`}`}>
      {label}
    </span>
  )
}

/** "Questions? Contact us at …" with the sender's name, email and phone. */
export function PortalContactFooter({ workspace }: { workspace: PortalWorkspace }) {
  const name = workspace.legal_name || workspace.name
  return (
    <footer className="portal-contact">
      <strong>{name}</strong>
      {(workspace.email || workspace.phone) && (
        <p>
          {workspace.email ? (
            <>
              Questions? Contact us at <a href={`mailto:${workspace.email}`}>{workspace.email}</a>
            </>
          ) : (
            'Questions? Contact us'
          )}
          {workspace.phone && (
            <>
              {workspace.email ? ' or call ' : ' on '}
              <a href={`tel:${workspace.phone.replace(/\s+/g, '')}`}>{workspace.phone}</a>
            </>
          )}
          .
        </p>
      )}
    </footer>
  )
}
