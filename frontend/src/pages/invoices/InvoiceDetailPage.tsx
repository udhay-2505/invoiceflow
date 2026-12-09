import { useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { downloadInvoicePdf } from '../../api/exports'
import { invoiceOverpaymentFrom, type InvoiceInput, type InvoiceOverpayment } from '../../api/invoices'
import { errorMessage } from '../../api/client'
import { Modal } from '../../components/shared/Modal'
import { useInvoice, useSetInvoiceArchived, useUpdateInvoice } from '../../hooks/useInvoices'
import { formatDate } from '../../utils/dates'
import { formatINR } from '../../utils/money'
import { DirectionBadge, DocumentViewer, PaymentStatusBadge, TimingStatusBadge } from './components'
import { DIRECTION_LABELS, dueHint, formatAmount } from './format'
import { ClientPortalCard } from '../parties/ClientPortalCard'
import { EmailHistory, SendInvoiceButton } from './InvoiceEmail'
import { InvoiceForm } from './InvoiceForm'
import { InvoiceLifecycleActions } from './InvoiceLifecycleActions'
import { LineItemsSection } from './LineItemsSection'
import { PaymentsSection } from './PaymentsSection'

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
  const [editing, setEditing] = useState(false)
  const [tab, setTab] = useState<'details' | 'lines'>('details')
  const [pdfError, setPdfError] = useState<string | null>(null)
  const [pdfBusy, setPdfBusy] = useState(false)
  // A save whose new total is below the amount paid, waiting for the user to confirm.
  const [overpayment, setOverpayment] = useState<{
    input: InvoiceInput
    details: InvoiceOverpayment
  } | null>(null)
  const [confirmError, setConfirmError] = useState<string | null>(null)

  if (isPending) return <p className="muted">Loading…</p>
  if (isError) return <p className="form-error">{errorMessage(error)}</p>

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
      <div className="page-header">
        <div>
          <Link to="/invoices" className="muted small">
            ← All invoices
          </Link>
          <h1>
            {invoice.invoice_number ? `Invoice ${invoice.invoice_number}` : 'Invoice (no number)'}{' '}
            <DirectionBadge direction={invoice.direction} />
          </h1>
          <div className="badge-row">
            {pending ? (
              <span className="badge status-pending">Pending review</span>
            ) : (
              <>
                <PaymentStatusBadge status={invoice.payment_status} />
                <TimingStatusBadge status={invoice.timing_status} />
                {hint && <span className="muted small">{hint}</span>}
              </>
            )}
          </div>
        </div>
        <div className="actions">
          {pending ? (
            <Link to={`/invoices/${invoice.id}/review`} className="btn-primary">
              Review &amp; confirm
            </Link>
          ) : (
            !editing && (
              <>
                {/* Archived invoices are read-only (the API answers 405); unarchive to edit. */}
                {!invoice.is_archived && (
                  <button type="button" className="btn-primary" onClick={() => setEditing(true)}>
                    Edit
                  </button>
                )}
                <SendInvoiceButton invoice={invoice} />
                <button
                  type="button"
                  className="btn-secondary"
                  disabled={pdfBusy}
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
                </button>
                <InvoiceLifecycleActions
                  invoice={invoice}
                  variant="buttons"
                  onDeleted={() => navigate('/invoices', { replace: true })}
                />
              </>
            )
          )}
        </div>
      </div>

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
        <>
        {hasLines && (
          <div className="page-tabs" role="tablist" aria-label="Invoice sections">
            <button
              type="button"
              role="tab"
              id="tab-details"
              aria-selected={tab === 'details'}
              aria-controls="panel-invoice"
              onClick={() => setTab('details')}
            >
              Details
            </button>
            <button
              type="button"
              role="tab"
              id="tab-lines"
              aria-selected={tab === 'lines'}
              aria-controls="panel-invoice"
              onClick={() => setTab('lines')}
            >
              Line Items ({invoice.line_items?.length})
            </button>
          </div>
        )}
        {hasLines && tab === 'lines' ? (
          <div role="tabpanel" id="panel-invoice" aria-labelledby="tab-lines">
            <LineItemsSection invoice={invoice} />
          </div>
        ) : (
        <div className="detail-grid" {...(hasLines ? { role: 'tabpanel', id: 'panel-invoice', 'aria-labelledby': 'tab-details' } : {})}>
          <section className="card">
            <h2>Details</h2>
            <dl className="dl">
              <Field
                label="Party"
                value={
                  invoice.party ? (
                    <Link to={`/parties/${invoice.party.id}`}>{invoice.party.display_name}</Link>
                  ) : null
                }
              />
              <Field label="Direction" value={DIRECTION_LABELS[invoice.direction]} />
              <Field label="Invoice number" value={invoice.invoice_number} />
              <Field label="Invoice date" value={formatDate(invoice.invoice_date)} />
              <Field label="Due date" value={formatDate(invoice.due_date)} />
              <Field label="Currency" value={invoice.currency} />
              <Field label="Description" value={invoice.description} />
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
          </section>

          <section className="card">
            <h2>Amounts</h2>
            <dl className="dl">
              <Field label="Subtotal" value={formatAmount(invoice.subtotal, invoice.currency)} />
              <Field label="Discount" value={formatAmount(invoice.discount, invoice.currency)} />
              <Field label="Tax" value={formatAmount(invoice.tax_amount, invoice.currency)} />
              <Field label="Total" value={<strong>{formatAmount(invoice.total, invoice.currency)}</strong>} />
              {!pending && (
                <>
                  <Field label="Paid" value={formatAmount(invoice.amount_paid, invoice.currency)} />
                  <Field label="Outstanding" value={formatAmount(invoice.outstanding, invoice.currency)} />
                  {invoice.overpaid && invoice.overpaid !== '0.00' && (
                    <Field label="Overpaid" value={formatAmount(invoice.overpaid, invoice.currency)} />
                  )}
                </>
              )}
            </dl>
          </section>

          {/* Manually created invoices have no source document. */}
          {(invoice.documents.length > 0 || !hasLines) && (
            <section className="card card-wide">
              <h2>Document</h2>
              <DocumentViewer documents={invoice.documents} />
            </section>
          )}

          {!pending && <PaymentsSection invoice={invoice} readOnly={invoice.is_archived} />}
          {!pending && <EmailHistory invoice={invoice} />}
          {!pending && invoice.party && invoice.direction === 'incoming' && (
            <ClientPortalCard partyId={invoice.party.id} compact />
          )}
        </div>
        )}
        </>
      )}
    </>
  )
}
