import { useEffect, useRef, useState } from 'react'
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom'
import type { InvoiceInput } from '../../api/invoices'
import { errorMessage } from '../../api/client'
import {
  useConfirmInvoice,
  useDeleteInvoice,
  useExtractInvoice,
  useExtraction,
  useInvoice,
  useUpdateInvoice,
} from '../../hooks/useInvoices'
import { DocumentViewer } from './components'
import { InvoiceForm } from './InvoiceForm'
import { PageSkeleton } from '../../components/ui/Skeleton'

/**
 * Review a pending invoice: document on the left, AI-prefilled form on the right.
 *
 * On first visit the invoice is extracted automatically; afterwards the saved
 * extraction is shown (and can be re-run). Extraction failure never blocks the user:
 * the form stays fully usable for manual entry.
 */
export default function InvoiceReviewPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const invoiceQuery = useInvoice(id)
  const invoice = invoiceQuery.data
  const pending = invoice?.review_status === 'pending_review'
  const extractionQuery = useExtraction(id, pending)
  const extract = useExtractInvoice(id!)
  const update = useUpdateInvoice(id!)
  const confirm = useConfirmInvoice(id!)
  const discard = useDeleteInvoice()
  const [confirming, setConfirming] = useState(false)
  const autoStarted = useRef(false)

  // Auto-extract once when there's no saved extraction yet.
  const needsExtraction = pending && extractionQuery.isSuccess && extractionQuery.data === null
  useEffect(() => {
    if (needsExtraction && !autoStarted.current) {
      autoStarted.current = true
      extract.mutate()
    }
  }, [needsExtraction, extract])

  if (invoiceQuery.isPending) return <PageSkeleton variant="detail" />
  if (invoiceQuery.isError) return <p className="form-error">{errorMessage(invoiceQuery.error)}</p>
  if (!invoice) return null
  // Confirmed invoices are edited from their detail page.
  if (!pending && !confirming) return <Navigate to={`/invoices/${invoice.id}`} replace />

  const extraction = extract.data?.extraction ?? extractionQuery.data?.extraction ?? null
  const extracting = extract.isPending || (needsExtraction && !extract.isError)
  const duplicate = extraction?.validation.duplicate_check

  const onSubmit = async (input: InvoiceInput) => {
    setConfirming(true)
    try {
      await update.mutateAsync(input) // save every field as shown…
      await confirm.mutateAsync() // …then confirm (server re-validates; 422 -> inline errors)
      navigate(`/invoices/${invoice.id}`, { replace: true })
    } catch (error) {
      setConfirming(false)
      throw error
    }
  }

  const onAutosave = async (patch: Partial<InvoiceInput>) => {
    await update.mutateAsync(patch)
  }

  const onReextract = () => {
    const ok = window.confirm(
      'Run extraction again? Fields you have edited are kept; the rest are refilled from the document.',
    )
    if (ok) extract.mutate()
  }

  const onDiscard = async () => {
    if (!window.confirm('Discard this upload? The invoice and its document will be deleted.')) return
    await discard.mutateAsync(invoice.id)
    navigate('/invoices', { replace: true })
  }

  return (
    <>
      <div className="page-header">
        <div>
          <Link to="/invoices" className="muted small">
            ← All invoices
          </Link>
          <h1>Review invoice</h1>
          <p className="muted">
            Check the details against the document, correct anything highlighted, then confirm.
          </p>
        </div>
        <div className="actions">
          <button
            type="button"
            className="btn-secondary"
            onClick={onReextract}
            disabled={extracting || confirming}
          >
            {extract.isPending && <span className="spinner" aria-hidden="true" />}
            Re-extract
          </button>
        </div>
      </div>

      {(extraction?.status === 'failed' || extract.isError) && !extracting && (
        <div className="warning-banner banner-orange" role="alert">
          <strong>Extraction failed.</strong>{' '}
          {extract.isError
            ? errorMessage(extract.error)
            : (extraction?.error?.message ?? 'The AI service couldn’t read this document.')}{' '}
          You can fill in the details manually.
        </div>
      )}
      {extraction?.status === 'partial' && !extracting && (
        <p className="info-banner">
          Some details couldn't be read from the document. Fields marked{' '}
          <span className="unverified">Unverified</span> need checking.
        </p>
      )}
      {duplicate?.is_duplicate && !extracting && (
        <div className="warning-banner" role="status">
          An invoice with this number already exists for this party. You can still save.
          {duplicate.matching_invoice_id && (
            <Link to={`/invoices/${duplicate.matching_invoice_id}`} target="_blank" rel="noreferrer">
              View the existing invoice
            </Link>
          )}
        </div>
      )}
      {discard.error && <p className="form-error">{errorMessage(discard.error)}</p>}

      <div className="review-layout">
        <section className="card review-document" aria-label="Document">
          <h2>Document</h2>
          <DocumentViewer documents={invoice.documents} />
        </section>
        <section className="review-form" aria-label="Invoice details">
          {extracting ? (
            <div className="extracting card" role="status" aria-live="polite">
              <span className="spinner spinner-lg" aria-hidden="true" />
              <strong>Extracting invoice details…</strong>
              <span className="muted small">This usually takes a few seconds.</span>
            </div>
          ) : extractionQuery.isPending ? (
            <PageSkeleton variant="lines" />
          ) : (
            <InvoiceForm
              // Remount on each extraction so the form shows the newly filled values.
              key={extraction?.extracted_at ?? 'manual'}
              invoice={invoice}
              extraction={extraction}
              submitLabel="Confirm & Save"
              requireReady
              onSubmit={onSubmit}
              onAutosave={onAutosave}
              extraActions={
                <button
                  type="button"
                  className="btn-danger"
                  onClick={onDiscard}
                  disabled={discard.isPending || confirming}
                >
                  Discard upload
                </button>
              }
            />
          )}
        </section>
      </div>
    </>
  )
}
