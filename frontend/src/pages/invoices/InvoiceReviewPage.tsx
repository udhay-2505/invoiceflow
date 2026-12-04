import { useState } from 'react'
import { Navigate, useNavigate, useParams } from 'react-router-dom'
import type { InvoiceInput } from '../../api/invoices'
import { errorMessage } from '../../api/client'
import {
  useConfirmInvoice,
  useDeleteInvoice,
  useInvoice,
  useUpdateInvoice,
} from '../../hooks/useInvoices'
import { DocumentViewer } from './components'
import { InvoiceForm } from './InvoiceForm'

/**
 * Review a pending invoice and confirm it. Phase 4 pre-fills the form from AI
 * extraction; for now the fields start empty and are entered by hand.
 */
export default function InvoiceReviewPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const { data: invoice, isPending, isError, error } = useInvoice(id)
  const update = useUpdateInvoice(id!)
  const confirm = useConfirmInvoice(id!)
  const discard = useDeleteInvoice()
  const [duplicateOf, setDuplicateOf] = useState<string | null>(null)
  // True from "Confirm & Save" until we navigate, so the cache flipping to 'confirmed'
  // mid-submit doesn't trigger the redirect below before a duplicate warning can show.
  const [submitting, setSubmitting] = useState(false)

  if (isPending) return <p className="muted">Loading…</p>
  if (isError) return <p className="form-error">{errorMessage(error)}</p>
  // Confirmed invoices are edited from their detail page.
  if (invoice.review_status === 'confirmed' && !submitting && duplicateOf === null)
    return <Navigate to={`/invoices/${invoice.id}`} replace />

  const onSubmit = async (input: InvoiceInput) => {
    setSubmitting(true)
    try {
      await update.mutateAsync(input) // save the reviewed fields…
      const confirmed = await confirm.mutateAsync() // …then confirm (server re-validates)
      if (confirmed.duplicate_warning) {
        setDuplicateOf(confirmed.duplicate_invoice_ids[0] ?? '')
        return
      }
      navigate(`/invoices/${invoice.id}`, { replace: true })
    } catch (error) {
      setSubmitting(false)
      throw error // InvoiceForm shows field errors
    }
  }

  const onDiscard = async () => {
    if (!window.confirm('Discard this upload? The invoice and its document will be deleted.')) return
    await discard.mutateAsync(invoice.id)
    navigate('/invoices', { replace: true })
  }

  if (duplicateOf !== null) {
    return (
      <>
        <h1>Invoice saved</h1>
        <div className="warning-banner" role="alert">
          <strong>Possible duplicate.</strong> Another confirmed invoice has the same invoice number,
          party and total. This one has been saved and flagged so you can check it.
          <div className="actions">
            <button type="button" className="btn-primary" onClick={() => navigate(`/invoices/${invoice.id}`, { replace: true })}>
              View this invoice
            </button>
            {duplicateOf && (
              <button type="button" className="btn-secondary" onClick={() => navigate(`/invoices/${duplicateOf}`)}>
                View the earlier invoice
              </button>
            )}
          </div>
        </div>
      </>
    )
  }

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Review invoice</h1>
          <p className="muted">
            Check the details against the document, fill in anything missing, then confirm.
          </p>
        </div>
      </div>
      {discard.error && <p className="form-error">{errorMessage(discard.error)}</p>}
      <div className="review-layout">
        <section className="card review-document">
          <h2>Document</h2>
          <DocumentViewer documents={invoice.documents} />
        </section>
        <section className="review-form">
          <InvoiceForm
            invoice={invoice}
            submitLabel="Confirm & Save"
            onSubmit={onSubmit}
            extraActions={
              <button type="button" className="btn-danger" onClick={onDiscard} disabled={discard.isPending}>
                Discard upload
              </button>
            }
          />
        </section>
      </div>
    </>
  )
}
