import { ArrowLeft, Download, Pencil } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { downloadInvoicePdf } from '../../api/exports'
import { invoiceOverpaymentFrom, type InvoiceInput, type InvoiceOverpayment } from '../../api/invoices'
import { errorMessage } from '../../api/client'
import { Topbar } from '../../components/layout/Topbar'
import { Badge } from '../../components/ui/Badge'
import { Button, ButtonLink } from '../../components/ui/Button'
import { Card, CardHeader } from '../../components/ui/Card'
import { Modal } from '../../components/ui/Modal'
import { SkeletonCard } from '../../components/ui/Skeleton'
import { useInvoice, useSetInvoiceArchived, useUpdateInvoice } from '../../hooks/useInvoices'
import { formatDate } from '../../utils/format'
import '../../styles/pages/invoices.css'
import { formatINR } from '../../utils/money'
import { DirectionBadge, DocumentViewer, PaymentProgress, PaymentStatusBadge, TimingStatusBadge } from './components'
import { DIRECTION_LABELS, dueHint, formatAmount } from './format'
import { ClientPortalCard } from '../parties/ClientPortalCard'
import { EmailHistory, SendInvoiceButton } from './InvoiceEmail'
import { InvoiceForm } from './InvoiceForm'
import { InvoiceLifecycleActions } from './InvoiceLifecycleActions'
import { LineItemsSection } from './LineItemsSection'
import { ShippingSection } from './shipping/ShippingSection'
import { PaymentsSection } from './PaymentsSection'
import { canCollectOnline } from './onlinePayment'
import { CollectPaymentButton } from './PayNowButton'
import { useMe } from '../../hooks/useAuth'
import { useWorkspaceSettings } from '../../hooks/useSettings'

/** Placeholder with the page's two-column shape. */
function DetailSkeleton() {
  return (
    <div className="detail-layout" role="status" aria-label="Loading invoice">
      <div className="detail-main">
        <SkeletonCard lines={5} />
        <SkeletonCard lines={4} />
      </div>
      <div className="detail-side">
        <SkeletonCard lines={3} />
        <SkeletonCard lines={5} />
      </div>
    </div>
  )
}

function TotalRow({ label, value, strong = false }: { label: string; value: ReactNode; strong?: boolean }) {
  return (
    <div className={`totals-row${strong ? ' is-strong' : ''}`}>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}

function Field({ label, value }: { label: string; value: ReactNode }) {
  const empty = value === null || value === undefined || value === '' || value === '—'
  return (
    <div className="dl-row">
      <dt>{label}</dt>
      <dd className={empty ? 'muted' : undefined}>{empty ? '—' : value}</dd>
    </div>
  )
}

export default function InvoiceDetailPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const unarchive = useSetInvoiceArchived()
  const { data: invoice, isPending, isError, error } = useInvoice(id)
  const update = useUpdateInvoice(id!)
  const workspaceName = useMe().data?.workspace.name ?? ''
  const razorpayEnabled = useWorkspaceSettings().data?.razorpay_enabled ?? false
  const [editing, setEditing] = useState(false)
  const [pdfError, setPdfError] = useState<string | null>(null)
  const [pdfBusy, setPdfBusy] = useState(false)
  // A save whose new total is below the amount paid, waiting for the user to confirm.
  const [overpayment, setOverpayment] = useState<{
    input: InvoiceInput
    details: InvoiceOverpayment
  } | null>(null)
  const [confirmError, setConfirmError] = useState<string | null>(null)

  if (isPending)
    return (
      <>
        <Topbar title="Invoice" />
        <DetailSkeleton />
      </>
    )
  if (isError)
    return (
      <>
        <Topbar title="Invoice" />
        <p className="form-error">{errorMessage(error)}</p>
      </>
    )

  const pending = invoice.review_status === 'pending_review'
  const hasLines = (invoice.line_items?.length ?? 0) > 0
  const hint = dueHint(invoice)

  const onSave = async (input: InvoiceInput) => {
    try {
      await update.mutateAsync(input)
      setEditing(false)
    } catch (error) {
      const details = invoiceOverpaymentFrom(error)
      if (!details) throw error // the form shows field/other errors
      setConfirmError(null)
      setOverpayment({ input, details })
    }
  }

  const onConfirmOverpayment = async () => {
    if (!overpayment) return
    setConfirmError(null)
    try {
      await update.mutateAsync({ ...overpayment.input, is_overpayment_confirmed: true })
      setOverpayment(null)
      setEditing(false)
    } catch (error) {
      setConfirmError(errorMessage(error))
    }
  }

  return (
    <>
      <Topbar
        title={
          <span className="topbar-title-row">
            <Link to="/invoices" className="ui-btn-icon" aria-label="All invoices" title="All invoices">
              <ArrowLeft size={16} aria-hidden="true" />
            </Link>
            {invoice.invoice_number ? `Invoice ${invoice.display_number || invoice.invoice_number}` : 'Invoice (no number)'}
            <DirectionBadge direction={invoice.direction} />
            {invoice.invoice_type === 'shipping' && <Badge tone="info">Shipping</Badge>}
          </span>
        }
        subtitle={invoice.party?.display_name ?? 'No party'}
        actions={
          pending ? (
            <ButtonLink to={`/invoices/${invoice.id}/review`} variant="primary">
              Review &amp; confirm
            </ButtonLink>
          ) : (
            !editing &&
            !invoice.is_archived && (
              <Button variant="primary" icon={<Pencil size={14} aria-hidden="true" />} onClick={() => setEditing(true)}>
                Edit
              </Button>
            )
          )
        }
      />

      {pdfError && (
        <p className="form-error" role="alert">
          {pdfError}
        </p>
      )}

      {invoice.is_archived && (
        <div className="archived-banner" role="status">
          <span>
            <strong>Archived.</strong> This invoice is hidden from the main list and is read-only:
            unarchive it to edit the invoice or its payments.
          </span>
          <button
            type="button"
            className="btn-secondary btn-small"
            onClick={() => unarchive.mutate({ id: invoice.id, archived: false })}
            disabled={unarchive.isPending}
          >
            Unarchive
          </button>
          {unarchive.error && <span className="field-error">{errorMessage(unarchive.error)}</span>}
        </div>
      )}

      {invoice.is_duplicate_flag && (
        <div className="warning-banner" role="status">
          <strong>Possible duplicate:</strong> another confirmed invoice has the same number, party
          and total. Check it isn't recorded twice.
        </div>
      )}

      {overpayment && (
        <Modal
          title="Total below amount paid?"
          onClose={() => setOverpayment(null)}
          closeDisabled={update.isPending}
        >
          <p>
            Payments of <strong>{formatINR(overpayment.details.totalPaidPaise)}</strong> are
            already recorded. A total of{' '}
            <strong>{formatINR(overpayment.details.newTotalPaise)}</strong> would make this invoice
            overpaid by{' '}
            <strong>
              {formatINR(overpayment.details.totalPaidPaise - overpayment.details.newTotalPaise)}
            </strong>
            .
          </p>
          {confirmError && (
            <p className="form-error" role="alert">
              {confirmError}
            </p>
          )}
          <div className="form-actions">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setOverpayment(null)}
              disabled={update.isPending}
            >
              Keep editing
            </button>
            <button
              type="button"
              className="btn-primary"
              onClick={onConfirmOverpayment}
              disabled={update.isPending}
            >
              {update.isPending ? 'Saving…' : 'Save as overpaid'}
            </button>
          </div>
        </Modal>
      )}

      {editing ? (
        <InvoiceForm
          invoice={invoice}
          submitLabel="Save changes"
          onSubmit={onSave}
          onCancel={() => setEditing(false)}
          amountsLocked={hasLines}
        />
      ) : (
        <div className="detail-layout">
          <div className="detail-main">
            <Card aria-labelledby="invoice-summary-title">
              <CardHeader
                titleId="invoice-summary-title"
                title="Summary"
                actions={
                  pending ? (
                    <Badge tone="warning">Pending review</Badge>
                  ) : (
                    <span className="badge-row">
                      <PaymentStatusBadge status={invoice.payment_status} />
                      <TimingStatusBadge status={invoice.timing_status} />
                    </span>
                  )
                }
              />
              <dl className="detail-facts">
                <Field
                  label="Party"
                  value={invoice.party ? <Link to={`/parties/${invoice.party.id}`}>{invoice.party.display_name}</Link> : null}
                />
                <Field label="Direction" value={DIRECTION_LABELS[invoice.direction]} />
                <Field label="Invoice number" value={invoice.invoice_number} />
                <Field label="Invoice date" value={formatDate(invoice.invoice_date)} />
                <Field
                  label="Due date"
                  value={
                    invoice.due_date ? (
                      <>
                        {formatDate(invoice.due_date)}
                        {hint && !pending && <span className={`cell-caption timing-${invoice.timing_status}`}>{hint}</span>}
                      </>
                    ) : null
                  }
                />
                <Field label="Currency" value={invoice.currency} />
                {!pending && (
                  <Field
                    label="Last emailed"
                    value={
                      invoice.email_sent_at
                        ? new Date(invoice.email_sent_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })
                        : null
                    }
                  />
                )}
              </dl>
            </Card>

            {hasLines && <LineItemsSection invoice={invoice} readOnly={pending} />}
            {!pending && <ShippingSection invoice={invoice} readOnly={invoice.is_archived} />}

            {/* Manually created invoices have no source document. */}
            {(invoice.documents.length > 0 || !hasLines) && (
              <Card aria-labelledby="invoice-document-title">
                <CardHeader titleId="invoice-document-title" title="Document" />
                <div className="ui-card-body">
                  <DocumentViewer documents={invoice.documents} />
                </div>
              </Card>
            )}

            {!pending && <PaymentsSection invoice={invoice} readOnly={invoice.is_archived} />}
            {!pending && <EmailHistory invoice={invoice} />}
          </div>

          <aside className="detail-side" aria-label="Invoice actions and totals">
            {!pending && (
              <Card aria-labelledby="invoice-actions-title">
                <CardHeader titleId="invoice-actions-title" title="Actions" />
                <div className="ui-card-body detail-actions">
                  <SendInvoiceButton invoice={invoice} />
                  {canCollectOnline(invoice) && (
                    <CollectPaymentButton
                      invoice={invoice}
                      workspaceName={workspaceName}
                      razorpayEnabled={razorpayEnabled}
                    />
                  )}
                  <Button
                    icon={<Download size={14} aria-hidden="true" />}
                    loading={pdfBusy}
                    onClick={async () => {
                      setPdfError(null)
                      setPdfBusy(true)
                      try {
                        await downloadInvoicePdf(invoice.id)
                      } catch (error) {
                        setPdfError(errorMessage(error))
                      } finally {
                        setPdfBusy(false)
                      }
                    }}
                  >
                    {pdfBusy ? 'Preparing…' : 'Download PDF'}
                  </Button>
                  <InvoiceLifecycleActions
                    invoice={invoice}
                    variant="buttons"
                    onDeleted={() => navigate('/invoices', { replace: true })}
                  />
                </div>
              </Card>
            )}

            <Card aria-labelledby="invoice-totals-title">
              <CardHeader titleId="invoice-totals-title" title="Totals" />
              <dl className="totals">
                <TotalRow label="Subtotal" value={formatAmount(invoice.subtotal, invoice.currency)} />
                <TotalRow label="Discount" value={formatAmount(invoice.discount, invoice.currency)} />
                <TotalRow label="Tax" value={formatAmount(invoice.tax_amount, invoice.currency)} />
                <TotalRow label="Total" value={formatAmount(invoice.total, invoice.currency)} strong />
                {!pending && (
                  <>
                    <TotalRow label="Paid" value={formatAmount(invoice.amount_paid, invoice.currency)} />
                    <TotalRow label="Outstanding" value={formatAmount(invoice.outstanding, invoice.currency)} strong />
                    {invoice.overpaid && invoice.overpaid !== '0.00' && (
                      <TotalRow label="Overpaid" value={formatAmount(invoice.overpaid, invoice.currency)} />
                    )}
                  </>
                )}
              </dl>
              {!pending && (
                <div className="totals-progress">
                  <PaymentProgress invoice={invoice} />
                </div>
              )}
            </Card>

            {!pending && invoice.party && invoice.direction === 'incoming' && (
              <ClientPortalCard partyId={invoice.party.id} compact />
            )}

            <Card aria-labelledby="invoice-notes-title">
              <CardHeader titleId="invoice-notes-title" title="Notes" />
              <p className={`ui-card-body detail-notes${invoice.description ? '' : ' muted'}`}>
                {invoice.description || 'No notes'}
              </p>
            </Card>
          </aside>
        </div>
      )}
    </>
  )
}
