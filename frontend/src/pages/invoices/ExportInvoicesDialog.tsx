import { Download, FileCode2, FileSpreadsheet, Info } from 'lucide-react'
import { useState } from 'react'
import { exportInvoicesTally, exportInvoicesXlsx } from '../../api/exports'
import { Button } from '../../components/ui/Button'
import { Input } from '../../components/ui/Input'
import { Modal } from '../../components/ui/Modal'
import { Select } from '../../components/ui/Select'
import { useMe } from '../../hooks/useAuth'
import { useParties } from '../../hooks/useParties'
import type { InvoiceDirection } from '../../types/api'
import {
  EXPORT_STATUSES,
  RANGE_PRESETS,
  exportStatusFor,
  presetRange,
  type ExportRangePreset,
  type ExportStatus,
} from './exportRange'

type ExportFormat = 'xlsx' | 'tally'

/** Ledger names the Tally XML uses (apps/export/tally.py); they must exist in Tally. */
const TALLY_LEDGERS = ['IGST', 'CGST', 'SGST'] as const

/**
 * "Export invoices" modal: pick a format (Excel or Tally XML), a date range and status.
 * The list's direction tab carries over, and its status chip preselects the status.
 */
export function ExportInvoicesDialog({
  today,
  direction,
  listStatus,
  onClose,
  onExportCsv,
}: {
  /** YYYY-MM-DD in the workspace timezone */
  today: string
  direction: '' | InvoiceDirection
  listStatus: string
  onClose: () => void
  /** Download the list exactly as filtered, as CSV. */
  onExportCsv: () => void
}) {
  const [preset, setPreset] = useState<ExportRangePreset>('this_month')
  const [custom, setCustom] = useState(() => presetRange('this_month', today))
  const [status, setStatus] = useState<ExportStatus>(() => exportStatusFor(listStatus))
  const [partyId, setPartyId] = useState('') // '' = all clients
  const [format, setFormat] = useState<ExportFormat>('xlsx')
  const workspace = useMe().data?.workspace
  const [company, setCompany] = useState<string | null>(null) // null = workspace default
  const defaultCompany = workspace ? workspace.legal_name || workspace.name : ''
  const tallyCompany = (company ?? defaultCompany).trim()
  // Active parties, A–Z (the API's page cap is 100).
  const parties = useParties({ page_size: 100 })
  const partyOptions = parties.data?.data ?? []
  const moreParties = (parties.data?.meta.total ?? 0) > partyOptions.length
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const range = preset === 'custom' ? custom : presetRange(preset, today)
  const missing = !range.from || !range.to
  const inverted = !missing && range.from > range.to

  const onDownload = async () => {
    setBusy(true)
    setError(null)
    try {
      const params = {
        from: range.from,
        to: range.to,
        status,
        direction: direction || undefined,
        party_id: partyId || undefined,
      }
      if (format === 'tally') await exportInvoicesTally({ ...params, company: tallyCompany || '-' })
      else await exportInvoicesXlsx({ ...params, format: 'xlsx' })
      onClose()
    } catch {
      setError('Export failed — please try again.')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="Export invoices" onClose={onClose} closeDisabled={busy}>
      <div className="export-dialog">
        <div className="filter-field">
          <span className="ui-label" id="export-format-label">
            Format
          </span>
          <div className="segmented-flat" role="group" aria-labelledby="export-format-label">
            <button type="button" aria-pressed={format === 'xlsx'} onClick={() => setFormat('xlsx')}>
              Excel (.xlsx)
            </button>
            <button type="button" aria-pressed={format === 'tally'} onClick={() => setFormat('tally')}>
              Export to Tally XML
            </button>
          </div>
        </div>

        {format === 'tally' && (
          <>
            <div className="tally-info" role="note">
              <Info size={15} aria-hidden="true" />
              <div>
                <p>Before importing, ensure your Tally company has these ledgers:</p>
                <ul>
                  <li>One ledger per client/supplier (matching names exactly)</li>
                  <li>{TALLY_LEDGERS.join(', ')} tax ledgers</li>
                  <li>
                    A sales/income ledger named <strong>Service Income</strong>
                  </li>
                  <li>
                    A purchase/expense ledger named <strong>Purchase</strong>
                  </li>
                  <li>
                    A <strong>Round Off</strong> ledger, if you export shipping invoices
                  </li>
                </ul>
                <p className="muted">
                  Receivables become Sales vouchers and payables (bills) Purchase vouchers. In TallyPrime: Gateway of
                  Tally → Import → Data → Vouchers.
                </p>
              </div>
            </div>
            <Input
              label="Tally company name"
              value={company ?? defaultCompany}
              maxLength={100}
              onChange={(e) => setCompany(e.target.value)}
              hint="Must match the company name in Tally exactly. Leave it blank to import into the company that's open."
            />
          </>
        )}

        <div className="filter-field">
          <span className="ui-label" id="export-range-label">
            Invoice date
          </span>
          <div className="segmented-flat" role="group" aria-labelledby="export-range-label">
            {RANGE_PRESETS.map((option) => (
              <button key={option.value} type="button" aria-pressed={preset === option.value} onClick={() => setPreset(option.value)}>
                {option.label}
              </button>
            ))}
          </div>
          {preset === 'custom' ? (
            <div className="date-range" role="group" aria-label="Custom date range">
              <input
                type="date"
                aria-label="From date"
                value={custom.from}
                max={custom.to || undefined}
                aria-invalid={inverted}
                onChange={(e) => setCustom((c) => ({ ...c, from: e.target.value }))}
              />
              <span className="muted" aria-hidden="true">
                –
              </span>
              <input
                type="date"
                aria-label="To date"
                value={custom.to}
                min={custom.from || undefined}
                aria-invalid={inverted}
                onChange={(e) => setCustom((c) => ({ ...c, to: e.target.value }))}
              />
            </div>
          ) : (
            <small className="muted">
              {range.from} to {range.to}
            </small>
          )}
          {missing && <small className="field-error">Choose both dates.</small>}
          {inverted && (
            <small className="field-error" role="alert">
              "To" must be on or after "From".
            </small>
          )}
        </div>

        <Select
          label="Client"
          value={partyId}
          onChange={(e) => setPartyId(e.target.value)}
          disabled={parties.isPending}
          hint={
            parties.isError
              ? 'Could not load clients; exporting all.'
              : moreParties
                ? `Showing the first ${partyOptions.length} clients A–Z.`
                : undefined
          }
        >
          <option value="">{parties.isPending ? 'Loading clients…' : 'All clients'}</option>
          {partyOptions.map((party) => (
            <option key={party.id} value={party.id}>
              {party.display_name}
            </option>
          ))}
        </Select>

        <div className="filter-field">
          <span className="ui-label" id="export-status-label">
            Status
          </span>
          <div className="segmented-flat" role="group" aria-labelledby="export-status-label">
            {EXPORT_STATUSES.map((option) => (
              <button key={option.value} type="button" aria-pressed={status === option.value} onClick={() => setStatus(option.value)}>
                {option.label}
              </button>
            ))}
          </div>
          <small className="muted">
            Unpaid includes partially paid invoices.
            {direction && ` Only ${direction} invoices (from the list's direction filter).`}
          </small>
        </div>

        {error && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}

        <div className="export-dialog-actions">
          <button
            type="button"
            className="btn-link"
            onClick={() => {
              onExportCsv()
              onClose()
            }}
            disabled={busy}
          >
            Export the current list as CSV instead
          </button>
          <Button
            variant="primary"
            icon={busy ? undefined : <Download size={14} aria-hidden="true" />}
            loading={busy}
            disabled={missing || inverted}
            onClick={onDownload}
          >
            {busy ? 'Preparing…' : format === 'tally' ? 'Download .xml' : 'Download .xlsx'}
          </Button>
        </div>
        <p className="export-dialog-note muted">
          {format === 'tally' ? (
            <FileCode2 size={13} aria-hidden="true" />
          ) : (
            <FileSpreadsheet size={13} aria-hidden="true" />
          )}{' '}
          Amounts in rupees. Archived and pending-review invoices are left out.
        </p>
      </div>
    </Modal>
  )
}
