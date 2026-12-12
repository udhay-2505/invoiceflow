import { Link, useSearchParams } from 'react-router-dom'
import { useWorkspaceSettings } from '../../hooks/useSettings'
import { ManualInvoiceForm } from './ManualInvoiceForm'
import { UploadPanel } from './UploadPanel'
import { PageSkeleton } from '../../components/ui/Skeleton'

type Tab = 'upload' | 'manual'

/** /invoices/new — upload a document (existing flow) or create an invoice by hand. */
export default function NewInvoicePage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const tab: Tab = searchParams.get('tab') === 'upload' ? 'upload' : 'manual'
  const select = (next: Tab) => setSearchParams({ tab: next }, { replace: true })
  // The manual form's defaults (tax rate, payment terms) come from settings: wait for them.
  const settingsReady = !useWorkspaceSettings().isPending

  return (
    <>
      <div className="page-header">
        <div>
          <Link to="/invoices" className="muted small">
            ← All invoices
          </Link>
          <h1>New invoice</h1>
        </div>
      </div>

      <div className="page-tabs" role="tablist" aria-label="How to create the invoice">
        <button
          type="button"
          role="tab"
          id="tab-upload"
          aria-selected={tab === 'upload'}
          aria-controls="panel-upload"
          onClick={() => select('upload')}
        >
          Upload Document
        </button>
        <button
          type="button"
          role="tab"
          id="tab-manual"
          aria-selected={tab === 'manual'}
          aria-controls="panel-manual"
          onClick={() => select('manual')}
        >
          Create Manually
        </button>
      </div>

      {tab === 'upload' ? (
        <div role="tabpanel" id="panel-upload" aria-labelledby="tab-upload">
          <UploadPanel />
        </div>
      ) : (
        <div role="tabpanel" id="panel-manual" aria-labelledby="tab-manual">
          {settingsReady ? <ManualInvoiceForm /> : <PageSkeleton variant="form" />}
        </div>
      )}
    </>
  )
}
