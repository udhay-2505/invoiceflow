import { useState } from 'react'
import { errorMessage } from '../../api/client'
import { useSetInvoiceArchived } from '../../hooks/useInvoices'
import type { Invoice } from '../../types/api'
import { hasPayments } from './format'
import { InvoiceActionDialogs, type InvoiceDialog } from './InvoiceActionDialogs'

/**
 * Archive / Unarchive / Delete buttons for a confirmed invoice (detail page), with
 * confirmation modals.
 *
 *   not archived, no payments: Archive + Delete     archived, no payments: Unarchive + Delete
 *   not archived, payments:    Archive              archived, payments:    Unarchive
 *
 * The invoice list uses its own row menu (RowActionsMenu) with the same dialogs.
 */
export function InvoiceLifecycleActions({
  invoice,
  onDeleted,
}: {
  invoice: Invoice
  /** Kept for compatibility; only inline buttons are rendered now. */
  variant?: 'buttons'
  onDeleted?: () => void
}) {
  const unarchive = useSetInvoiceArchived()
  const [dialog, setDialog] = useState<InvoiceDialog>(null)

  if (invoice.review_status !== 'confirmed') return null

  return (
    <>
      {invoice.is_archived ? (
        <button
          type="button"
          className="btn-secondary"
          onClick={() => unarchive.mutate({ id: invoice.id, archived: false })}
          disabled={unarchive.isPending}
        >
          Unarchive
        </button>
      ) : (
        <button type="button" className="btn-secondary" onClick={() => setDialog({ kind: 'archive', invoice })}>
          Archive
        </button>
      )}
      {!hasPayments(invoice) && (
        <button type="button" className="btn-danger" onClick={() => setDialog({ kind: 'delete', invoice })}>
          Delete
        </button>
      )}
      {unarchive.error && <p className="form-error">{errorMessage(unarchive.error)}</p>}
      <InvoiceActionDialogs dialog={dialog} onClose={() => setDialog(null)} onDeleted={() => onDeleted?.()} />
    </>
  )
}
