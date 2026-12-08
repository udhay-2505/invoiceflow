import { errorMessage } from '../../api/client'
import { Modal } from '../../components/shared/Modal'
import { useDeleteInvoice, useSetInvoiceArchived } from '../../hooks/useInvoices'
import type { Invoice } from '../../types/api'

export type InvoiceDialog = { kind: 'archive' | 'delete'; invoice: Invoice } | null

/**
 * Confirmation modals for archiving and deleting an invoice (shared by the invoice list's
 * row menu and the detail page). Render once; `dialog` says which modal is open.
 * Both mutations refresh the invoice caches (see hooks/useInvoices).
 */
export function InvoiceActionDialogs({
  dialog,
  onClose,
  onDeleted,
}: {
  dialog: InvoiceDialog
  onClose: () => void
  onDeleted?: (invoice: Invoice) => void
}) {
  const setArchived = useSetInvoiceArchived()
  const remove = useDeleteInvoice()
  if (!dialog) return null
  const { invoice } = dialog

  const close = () => {
    setArchived.reset()
    remove.reset()
    onClose()
  }

  const onArchive = async () => {
    try {
      await setArchived.mutateAsync({ id: invoice.id, archived: true })
      close()
    } catch {
      // shown in the modal
    }
  }

  const onDelete = async () => {
    try {
      await remove.mutateAsync(invoice.id)
      close()
      onDeleted?.(invoice)
    } catch {
      // shown in the modal (e.g. 409 when payments were recorded meanwhile)
    }
  }

  if (dialog.kind === 'archive') {
    return (
      <Modal title="Archive Invoice?" onClose={close} closeDisabled={setArchived.isPending}>
        <p>Archive this invoice? It will be hidden from the main list. You can unarchive it later.</p>
        {setArchived.error && <p className="form-error">{errorMessage(setArchived.error)}</p>}
        <div className="form-actions">
          <button type="button" className="btn-secondary" onClick={close} disabled={setArchived.isPending}>
            Cancel
          </button>
          <button type="button" className="btn-primary" onClick={onArchive} disabled={setArchived.isPending}>
            {setArchived.isPending && <span className="spinner" aria-hidden="true" />}
            Archive
          </button>
        </div>
      </Modal>
    )
  }

  return (
    <Modal title="Delete Invoice?" onClose={close} closeDisabled={remove.isPending}>
      <p>This will permanently delete the invoice and its documents. This cannot be undone.</p>
      {remove.error && <p className="form-error">{errorMessage(remove.error)}</p>}
      <div className="form-actions">
        <button type="button" className="btn-secondary" onClick={close} disabled={remove.isPending}>
          Cancel
        </button>
        <button type="button" className="btn-delete" onClick={onDelete} disabled={remove.isPending}>
          {remove.isPending && <span className="spinner" aria-hidden="true" />}
          Delete
        </button>
      </div>
    </Modal>
  )
}
