import { useCallback, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { downloadReceipt } from '../../api/expenses'
import { Modal } from '../../components/shared/Modal'
import { Toast } from '../../components/shared/Toast'
import { useMe } from '../../hooks/useAuth'
import { useDeleteExpense, useDeleteReceipt, useExpense, useUploadReceipt } from '../../hooks/useExpenses'
import type { ExpenseReceipt } from '../../types/api'
import { formatDate } from '../../utils/dates'
import { formatAmount } from '../invoices/format'
import { formatFileSize, METHOD_LABELS } from './constants'
import { ExpenseFormModal } from './ExpenseFormModal'
import { PageSkeleton } from '../../components/ui/Skeleton'

const MAX_BYTES = 10 * 1024 * 1024
const ACCEPT = 'application/pdf,image/jpeg,image/png,image/webp'
const ALLOWED = new Set(ACCEPT.split(','))

function Field({ label, value }: { label: string; value: React.ReactNode }) {
  return (
    <div className="dl-row">
      <dt>{label}</dt>
      <dd>{value || '—'}</dd>
    </div>
  )
}

/** Drop zone + file picker. Size/type are pre-checked here; the server re-checks both. */
function ReceiptDropzone({ onFiles, busy }: { onFiles: (files: File[]) => void; busy: boolean }) {
  const input = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  return (
    <div
      className={`receipt-dropzone${over ? ' is-over' : ''}`}
      onDragOver={(e) => {
        e.preventDefault()
        setOver(true)
      }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => {
        e.preventDefault()
        setOver(false)
        onFiles(Array.from(e.dataTransfer.files))
      }}
    >
      <p>
        Drag receipts here, or{' '}
        <button type="button" className="btn-link" disabled={busy} onClick={() => input.current?.click()}>
          choose a file
        </button>
      </p>
      <p className="muted small">PDF, JPG, PNG or WebP, up to 10 MB each.</p>
      <input
        ref={input}
        type="file"
        accept={ACCEPT}
        multiple
        hidden
        aria-label="Upload receipt"
        onChange={(e) => {
          onFiles(Array.from(e.target.files ?? []))
          e.target.value = ''
        }}
      />
      {busy && (
        <p className="muted small" role="status">
          <span className="spinner" aria-hidden="true" />
          Uploading…
        </p>
      )}
    </div>
  )
}

/** /expenses/:id — every field, the receipts, and edit/delete for owners and admins. */
export default function ExpenseDetailPage() {
  const { id = '' } = useParams()
  const navigate = useNavigate()
  const canEdit = useMe().data?.role !== 'member' // UI hint; the server enforces roles
  const { data: expense, isPending, isError, error } = useExpense(id)
  const upload = useUploadReceipt()
  const removeReceipt = useDeleteReceipt()
  const removeExpense = useDeleteExpense()
  const [editing, setEditing] = useState(false)
  const [confirmDelete, setConfirmDelete] = useState(false)
  const [notice, setNotice] = useState<{
    text: string
    tone: 'success' | 'error'
  } | null>(null)
  const dismiss = useCallback(() => setNotice(null), [])

  if (isPending) return <PageSkeleton variant="detail" />
  if (isError) return <p className="form-error">{errorMessage(error)}</p>

  const money = (amount: string) => formatAmount(amount, expense.currency)

  const onFiles = async (files: File[]) => {
    for (const file of files) {
      if (file.size > MAX_BYTES) {
        setNotice({
          text: `${file.name} is larger than 10 MB.`,
          tone: 'error',
        })
        continue
      }
      if (file.type && !ALLOWED.has(file.type)) {
        setNotice({
          text: `${file.name}: upload a PDF, JPG, PNG or WebP file.`,
          tone: 'error',
        })
        continue
      }
      try {
        await upload.mutateAsync({ expenseId: expense.id, file })
        setNotice({ text: `${file.name} uploaded.`, tone: 'success' })
      } catch (err) {
        setNotice({
          text: `${file.name}: ${errorMessage(err)}`,
          tone: 'error',
        })
      }
    }
  }

  const onDownload = async (receipt: ExpenseReceipt) => {
    try {
      await downloadReceipt(receipt)
    } catch (err) {
      setNotice({ text: errorMessage(err), tone: 'error' })
    }
  }

  const onDeleteReceipt = async (receipt: ExpenseReceipt) => {
    if (!window.confirm(`Delete ${receipt.file_name}?`)) return
    try {
      await removeReceipt.mutateAsync({
        expenseId: expense.id,
        receiptId: receipt.id,
      })
      setNotice({ text: `${receipt.file_name} deleted.`, tone: 'success' })
    } catch (err) {
      setNotice({ text: errorMessage(err), tone: 'error' })
    }
  }

  return (
    <>
      <div className="page-header">
        <div>
          <Link to="/expenses" className="muted small">
            ← All expenses
          </Link>
          <h1>{expense.title}</h1>
          <p className="muted">
            {expense.category_label} · {formatDate(expense.date)}
            {expense.is_billable && <span className="badge badge-billable">Billable</span>}
          </p>
        </div>
        {canEdit && (
          <div className="actions">
            <button type="button" className="btn-primary" onClick={() => setEditing(true)}>
              Edit
            </button>
            <button type="button" className="btn-delete" onClick={() => setConfirmDelete(true)}>
              Delete
            </button>
          </div>
        )}
      </div>

      <div className="detail-grid">
        <section className="card" aria-labelledby="expense-details">
          <h2 id="expense-details">Details</h2>
          <dl className="dl">
            <Field label="Vendor" value={expense.vendor_name} />
            <Field label="Vendor GSTIN" value={expense.vendor_gstin} />
            <Field label="Reference number" value={expense.reference_number} />
            <Field label="Payment method" value={METHOD_LABELS[expense.payment_method]} />
            <Field
              label="Billable to"
              value={
                expense.is_billable && expense.party ? (
                  <Link to={`/parties/${expense.party.id}`}>{expense.party.name}</Link>
                ) : expense.is_billable ? (
                  'Billable'
                ) : (
                  'Not billable'
                )
              }
            />
            <Field label="Added by" value={expense.created_by_name} />
          </dl>
          {expense.notes && (
            <>
              <h3 className="small">Notes</h3>
              <p className="pre-wrap">{expense.notes}</p>
            </>
          )}
        </section>
        <section className="card" aria-labelledby="expense-amounts">
          <h2 id="expense-amounts">Amounts</h2>
          <dl className="dl">
            <Field label="Amount" value={money(expense.amount)} />
            <Field label="Tax" value={money(expense.tax)} />
            <Field label="Total" value={<strong>{money(expense.total)}</strong>} />
          </dl>
        </section>
      </div>

      <section className="card receipts-card" aria-labelledby="receipts-heading">
        <h2 id="receipts-heading">Receipts ({expense.receipts.length})</h2>
        {expense.receipts.length === 0 ? (
          <p className="muted">No receipts attached.</p>
        ) : (
          <ul className="receipt-list">
            {expense.receipts.map((r) => (
              <li key={r.id}>
                <span className="receipt-name">{r.file_name}</span>
                <span className="muted small">
                  {formatFileSize(r.file_size)} · {formatDate(r.uploaded_at.slice(0, 10))}
                  {r.uploaded_by_name ? ` · ${r.uploaded_by_name}` : ''}
                </span>
                <span className="receipt-actions">
                  <button type="button" className="btn-secondary btn-small" onClick={() => void onDownload(r)}>
                    Download
                  </button>
                  {canEdit && (
                    <button
                      type="button"
                      className="btn-delete btn-small"
                      disabled={removeReceipt.isPending}
                      onClick={() => void onDeleteReceipt(r)}
                    >
                      Delete
                    </button>
                  )}
                </span>
              </li>
            ))}
          </ul>
        )}
        {canEdit && <ReceiptDropzone onFiles={(files) => void onFiles(files)} busy={upload.isPending} />}
      </section>

      {editing && (
        <ExpenseFormModal
          expense={expense}
          onClose={() => setEditing(false)}
          onSaved={() => {
            setEditing(false)
            setNotice({ text: 'Expense saved.', tone: 'success' })
          }}
        />
      )}
      {confirmDelete && (
        <Modal
          title="Delete this expense?"
          onClose={() => setConfirmDelete(false)}
          closeDisabled={removeExpense.isPending}
        >
          <p>
            <strong>{expense.title}</strong> ({money(expense.total)})
            {expense.receipts.length > 0 &&
              ` and its ${expense.receipts.length} receipt${expense.receipts.length === 1 ? '' : 's'}`}{' '}
            will be deleted. This can't be undone.
          </p>
          <div className="form-actions">
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setConfirmDelete(false)}
              disabled={removeExpense.isPending}
            >
              Cancel
            </button>
            <button
              type="button"
              className="btn-delete"
              disabled={removeExpense.isPending}
              onClick={async () => {
                try {
                  await removeExpense.mutateAsync(expense.id)
                  navigate('/expenses', { replace: true })
                } catch (err) {
                  setConfirmDelete(false)
                  setNotice({ text: errorMessage(err), tone: 'error' })
                }
              }}
            >
              {removeExpense.isPending ? 'Deleting…' : 'Delete'}
            </button>
          </div>
        </Modal>
      )}
      {notice && <Toast message={notice.text} tone={notice.tone} onDismiss={dismiss} />}
    </>
  )
}
