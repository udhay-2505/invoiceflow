import { useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { exportReport, type ReportParams } from '../../api/reports'
import { useParties } from '../../hooks/useParties'
import { useReport } from '../../hooks/useReports'
import type {
  AgingReport,
  CashFlowReport,
  EstimateConversionReport,
  GstReport,
  GstRow,
  LedgerEntryType,
  PartyStatement,
  PLReport,
  ReportSlug,
  TrendMonth,
} from '../../types/reports'
import { currentFiscalYear, formatDate, isoDate, lastFiscalYear } from '../../utils/dates'
import { formatINR } from '../../utils/money'
import { EstimateStatusBadge } from '../estimates/components'
import { AGING_COLORS, CASH_IN, CASH_OUT, COSTS, REVENUE, type MonthRow } from './chartTheme'
import { AlertsTab } from './AlertsTab'
import { ClientsTab } from './ClientsTab'
import { ForecastSection } from './ForecastSection'
import { GoalsTab } from './GoalsTab'
import { HealthTab } from './HealthTab'
import { AgingDonut, MonthBars } from './ReportCharts'
import { PageSkeleton } from '../../components/ui/Skeleton'
import { CalendarRange } from 'lucide-react'
import { Topbar } from '../../components/layout/Topbar'
import { EmptyState } from '../../components/ui/EmptyState'
import '../../styles/pages/reports.css'

// --- periods (Indian fiscal year: 1 Apr – 31 Mar; GST quarters Apr–Jun, Jul–Sep, …) ---

type Preset =
  | 'this_month'
  | 'this_quarter'
  | 'last_quarter'
  | 'this_fy'
  | 'last_fy'
  | 'this_year'
  | 'last_year'
  | 'custom'

/** "This/Last FY" are Indian fiscal years (Apr–Mar); "This/Last Year" are calendar years. */
const PRESETS: { value: Preset; label: string }[] = [
  { value: 'this_month', label: 'This month' },
  { value: 'this_quarter', label: 'This quarter' },
  { value: 'last_quarter', label: 'Last quarter' },
  { value: 'this_fy', label: 'This FY' },
  { value: 'last_fy', label: 'Last FY' },
  { value: 'this_year', label: 'This year' },
  { value: 'last_year', label: 'Last year' },
  { value: 'custom', label: 'Custom' },
]

const DEFAULT_PRESET: Exclude<Preset, 'custom'> = 'this_fy'

interface Range {
  date_from: string
  date_to: string
}

function toRange({ from, to }: { from: Date; to: Date }): Range {
  return { date_from: isoDate(from), date_to: isoDate(to) }
}

function calendarYear(today: Date, offset = 0): Range {
  const year = today.getFullYear() + offset
  return { date_from: `${year}-01-01`, date_to: `${year}-12-31` }
}

function quarter(today: Date, offset = 0): Range {
  const first = new Date(today.getFullYear(), Math.floor(today.getMonth() / 3) * 3 + offset * 3, 1)
  const last = new Date(first.getFullYear(), first.getMonth() + 3, 0)
  return { date_from: isoDate(first), date_to: isoDate(last) }
}

function presetRange(preset: Exclude<Preset, 'custom'>, today = new Date()): Range {
  switch (preset) {
    case 'this_fy':
      return toRange(currentFiscalYear(today))
    case 'last_fy':
      return toRange(lastFiscalYear(today))
    case 'this_year':
      return calendarYear(today)
    case 'last_year':
      return calendarYear(today, -1)
    case 'this_quarter':
      return quarter(today)
    case 'last_quarter':
      return quarter(today, -1)
    case 'this_month':
      return {
        date_from: isoDate(new Date(today.getFullYear(), today.getMonth(), 1)),
        date_to: isoDate(new Date(today.getFullYear(), today.getMonth() + 1, 0)),
      }
  }
}

// --- tabs --------------------------------------------------------------------------------

type Tab =
  | 'pl'
  | 'cash-flow'
  | 'receivables'
  | 'payables'
  | 'gst'
  | 'party'
  | 'estimates'
  | 'health'
  | 'clients'
  | 'alerts'
  | 'goals'

/** `report` is the exportable report behind a tab; tabs without one have no period or export. */
const TABS: { value: Tab; label: string; report?: ReportSlug }[] = [
  { value: 'pl', label: 'P&L', report: 'pl' },
  { value: 'cash-flow', label: 'Cash flow', report: 'cash-flow' },
  { value: 'receivables', label: 'Receivables', report: 'receivables-aging' },
  { value: 'payables', label: 'Payables', report: 'payables-aging' },
  { value: 'gst', label: 'GST', report: 'gst-summary' },
  { value: 'party', label: 'Party statement', report: 'party-statement' },
  { value: 'estimates', label: 'Estimates', report: 'estimate-conversion' },
  { value: 'health', label: 'Business health' },
  { value: 'clients', label: 'Clients' },
  { value: 'alerts', label: 'Alerts' },
  { value: 'goals', label: 'Goals' },
]

/** Aging is a snapshot: as of the period's end, or today if that's still ahead. */
function asOf(range: Range): string {
  const today = isoDate(new Date())
  return range.date_to < today ? range.date_to : today
}

// --- small pieces -------------------------------------------------------------------------

function Tile({ label, paise, hint, tone }: { label: string; paise: number; hint?: ReactNode; tone?: 'good' | 'bad' }) {
  return (
    <div className={`stat-card${tone ? ` stat-card-${tone}` : ''}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{formatINR(paise)}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  )
}

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

function Loading<T>({
  query,
  children,
}: {
  query: { data: T | undefined; isPending: boolean; isError: boolean; error: unknown; isFetching: boolean }
  children: (data: T) => ReactNode
}) {
  if (query.isPending) return <PageSkeleton variant="cards" />
  if (query.isError) return <p className="form-error">{errorMessage(query.error)}</p>
  if (query.data === undefined) return null
  return <div className={query.isFetching ? "is-refreshing" : undefined}>{children(query.data)}</div>
}

// --- P&L -------------------------------------------------------------------------------------

function PLTab({ range }: { range: Range }) {
  const pl = useReport<PLReport>('pl', { ...range })
  const trend = useReport<TrendMonth[]>('revenue-trend', { months: 12 })
  const rows: MonthRow[] = (trend.data ?? []).map((m) => ({
    label: m.month_label,
    revenue: m.revenue_paise,
    cost: m.cost_paise,
  }))
  return (
    <div className="report-body">
      <Loading query={pl}>
        {(d) => (
          <div className="stat-row">
            <Tile label="Revenue" paise={d.revenue.total_paise} hint={`${plural(d.revenue.invoice_count, 'invoice')} · ${formatINR(d.revenue.collected_paise)} collected`} />
            <Tile label="Costs" paise={d.costs.total_paise} hint={`${plural(d.costs.invoice_count, 'bill')} · ${formatINR(d.costs.paid_paise)} paid`} />
            <Tile
              label={d.net_profit_paise >= 0 ? 'Net profit' : 'Net loss'}
              paise={d.net_profit_paise}
              hint="Revenue − costs (by invoice date)"
              tone={d.net_profit_paise >= 0 ? 'good' : 'bad'}
            />
          </div>
        )}
      </Loading>
      <Loading query={trend}>
        {() => (
          <div className="report-charts">
            <MonthBars title="Revenue trend" subtitle="Sales invoices, last 12 months" rows={rows} series={[REVENUE]} emptyText="No sales invoices in the last 12 months" />
            <MonthBars title="Revenue vs costs" subtitle="By invoice month, last 12 months" rows={rows} series={[REVENUE, COSTS]} emptyText="No invoices in the last 12 months" />
          </div>
        )}
      </Loading>
    </div>
  )
}

// --- Cash flow -------------------------------------------------------------------------------

function CashFlowTab({ range }: { range: Range }) {
  const query = useReport<CashFlowReport>('cash-flow', { ...range })
  return (
    <div className="report-body">
      <h2 className="report-section-title">Actual cash flow</h2>
      <ActualCashFlow query={query} />
      <h2 className="report-section-title">90-day forecast</h2>
      <ForecastSection />
    </div>
  )
}

function ActualCashFlow({ query }: { query: ReturnType<typeof useReport<CashFlowReport>> }) {
  return (
    <Loading query={query}>
      {(d) => (
        <div className="report-body">
          <div className="stat-row">
            <Tile label="Cash In" paise={d.cash_in_paise} hint="Payments received" />
            <Tile label="Cash Out" paise={d.cash_out_paise} hint="Payments made" />
            <Tile label="Net" paise={d.net_paise} tone={d.net_paise >= 0 ? 'good' : 'bad'} hint="Cash in − cash out" />
          </div>
          <MonthBars
            title="Cash in and out by month"
            subtitle="Recorded payments, by payment date"
            rows={d.by_month.map((m) => ({ label: m.month_label, cash_in: m.cash_in_paise, cash_out: m.cash_out_paise }))}
            series={[CASH_IN, CASH_OUT]}
            emptyText="No payments recorded in this period"
          />
        </div>
      )}
    </Loading>
  )
}

// --- Aging -----------------------------------------------------------------------------------

function AgingTab({ range, kind }: { range: Range; kind: 'receivables' | 'payables' }) {
  const slug = kind === 'receivables' ? 'receivables-aging' : 'payables-aging'
  const query = useReport<AgingReport>(slug, { as_of: asOf(range) })
  return (
    <Loading query={query}>
      {(d) => (
        <div className="report-body">
          <p className="muted small">
            {kind === 'receivables' ? 'Unpaid sales invoices' : 'Unpaid supplier bills'} as of {formatDate(d.as_of)} ·{' '}
            {plural(d.total_count, 'invoice')}, {formatINR(d.total_outstanding_paise)} outstanding
          </p>
          <div className="aging-layout">
            {d.total_outstanding_paise > 0 ? (
              <AgingDonut buckets={d.buckets} total={d.total_outstanding_paise} />
            ) : (
              <div className="chart-empty aging-empty">Nothing outstanding</div>
            )}
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Bucket</th>
                    <th className="num">Count</th>
                    <th className="num">Amount</th>
                    <th className="num">% of total</th>
                  </tr>
                </thead>
                <tbody>
                  {d.buckets.map((b, i) => (
                    <tr key={b.key}>
                      <td>
                        <span className="swatch" style={{ background: AGING_COLORS[i] }} aria-hidden="true" /> {b.label}
                      </td>
                      <td className="num">{b.count}</td>
                      <td className="num">{formatINR(b.total_paise)}</td>
                      <td className="num">{b.percent_of_total.toFixed(1)}%</td>
                    </tr>
                  ))}
                  <tr className="strong">
                    <td>Total</td>
                    <td className="num">{d.total_count}</td>
                    <td className="num">{formatINR(d.total_outstanding_paise)}</td>
                    <td className="num">{d.total_count ? '100.0%' : '—'}</td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
          <h2 className="report-subtitle">Most urgent: 90+ days past due</h2>
          {d.oldest_invoices.length === 0 ? (
            <p className="empty-state">Nothing is more than 90 days past due.</p>
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Invoice</th>
                    <th>Party</th>
                    <th>Due date</th>
                    <th className="num">Days overdue</th>
                    <th className="num">Outstanding</th>
                  </tr>
                </thead>
                <tbody>
                  {d.oldest_invoices.map((inv) => (
                    <tr key={inv.id}>
                      <td>
                        <Link to={`/invoices/${inv.id}`}>{inv.invoice_number || '(no number)'}</Link>
                      </td>
                      <td>{inv.party_name || '—'}</td>
                      <td>{formatDate(inv.due_date)}</td>
                      <td className="num">{inv.days_overdue ?? '—'}</td>
                      <td className="num">{formatINR(inv.outstanding_paise)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}
    </Loading>
  )
}

// --- GST ---------------------------------------------------------------------------------------

function GstTable({ title, rows, total }: { title: string; rows: GstRow[]; total: number }) {
  const taxable = rows.reduce((sum, r) => sum + r.taxable_paise, 0)
  return (
    <section className="card">
      <h2>{title}</h2>
      {rows.length === 0 ? (
        <p className="empty-state">No invoices in this period</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Rate</th>
                <th className="num">Taxable value</th>
                <th className="num">GST</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.rate_bps ?? 'none'}>
                  <td>{r.rate_percent === null ? 'Rate not itemised' : `${r.rate_percent}%`}</td>
                  <td className="num">{formatINR(r.taxable_paise)}</td>
                  <td className="num">{formatINR(r.tax_paise)}</td>
                </tr>
              ))}
              <tr className="strong">
                <td>Total</td>
                <td className="num">{formatINR(taxable)}</td>
                <td className="num">{formatINR(total)}</td>
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function GstTab({ range }: { range: Range }) {
  const query = useReport<GstReport>('gst-summary', { ...range })
  return (
    <Loading query={query}>
      {(d) => (
        <div className="report-body">
          <div className="stat-card stat-card-highlight">
            <div className="stat-label">Net GST liability (output − input)</div>
            <div className="stat-value">{formatINR(d.net_liability_paise)}</div>
            <div className="stat-hint">
              {d.net_liability_paise >= 0 ? 'Payable' : 'Input credit exceeds output'} · {formatINR(d.output_tax_paise)} collected,{' '}
              {formatINR(d.input_tax_paise)} paid
            </div>
          </div>
          <div className="report-charts">
            <GstTable title="Output GST (collected)" rows={d.output_gst} total={d.output_tax_paise} />
            <GstTable title="Input GST (paid)" rows={d.input_gst} total={d.input_tax_paise} />
          </div>
          <p className="report-note" role="note">
            {d.note} Uploaded invoices have no line items, so their GST shows as “Rate not itemised”.
          </p>
        </div>
      )}
    </Loading>
  )
}

// --- Party statement ----------------------------------------------------------------------------

const ENTRY_LABELS: Record<LedgerEntryType, string> = {
  invoice: 'Invoice',
  bill: 'Bill',
  payment_received: 'Payment received',
  payment_made: 'Payment made',
}

function money(paise: number) {
  return paise ? formatINR(paise) : '—'
}

function PartyTab({ range, partyId, setPartyId }: { range: Range; partyId: string; setPartyId: (id: string) => void }) {
  const [search, setSearch] = useState('')
  const parties = useParties({ search: search || undefined, page_size: 50, is_archived: false })
  const query = useReport<PartyStatement>('party-statement', { ...range, party_id: partyId }, !!partyId)
  const options = parties.data?.data ?? []
  return (
    <div className="report-body">
      <div className="statement-party-picker">
        <label>
          Search parties
          <input type="search" className="search-input" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Name…" />
        </label>
        <label>
          Party
          <select value={partyId} onChange={(e) => setPartyId(e.target.value)}>
            <option value="">Select a party…</option>
            {options.map((p) => (
              <option key={p.id} value={p.id}>
                {p.display_name}
              </option>
            ))}
            {partyId && !options.some((p) => p.id === partyId) && query.data && (
              <option value={partyId}>{query.data.party.name}</option>
            )}
          </select>
        </label>
      </div>
      {!partyId ? (
        <p className="empty-state">Choose a party to see their statement.</p>
      ) : (
        <Loading query={query}>
          {(d) => (
            <>
              <p className="muted small">
                Positive balance: {d.party.name} owes you. Negative: you owe {d.party.name}.
              </p>
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Date</th>
                      <th>Type</th>
                      <th>Reference</th>
                      <th className="num">Debit</th>
                      <th className="num">Credit</th>
                      <th className="num">Balance</th>
                    </tr>
                  </thead>
                  <tbody>
                    <tr className="strong">
                      <td>{formatDate(d.date_from)}</td>
                      <td colSpan={4}>Opening balance</td>
                      <td className="num">{formatINR(d.opening_balance_paise)}</td>
                    </tr>
                    {d.entries.map((e, i) => (
                      <tr key={`${e.invoice_id}-${e.type}-${i}`}>
                        <td>{formatDate(e.date)}</td>
                        <td>{ENTRY_LABELS[e.type]}</td>
                        <td>
                          <Link to={`/invoices/${e.invoice_id}`}>{e.reference || '(no number)'}</Link>
                        </td>
                        <td className="num">{money(e.debit_paise)}</td>
                        <td className="num">{money(e.credit_paise)}</td>
                        <td className="num">{formatINR(e.balance_paise)}</td>
                      </tr>
                    ))}
                    {d.entries.length === 0 && (
                      <tr>
                        <td colSpan={6} className="muted">
                          No invoices or payments in this period
                        </td>
                      </tr>
                    )}
                    <tr className="strong">
                      <td>{formatDate(d.date_to)}</td>
                      <td colSpan={2}>Closing balance</td>
                      <td className="num">{formatINR(d.total_debit_paise)}</td>
                      <td className="num">{formatINR(d.total_credit_paise)}</td>
                      <td className="num">{formatINR(d.closing_balance_paise)}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            </>
          )}
        </Loading>
      )}
    </div>
  )
}

// --- Estimates ------------------------------------------------------------------------------------

function EstimatesTab({ range }: { range: Range }) {
  const query = useReport<EstimateConversionReport>('estimate-conversion', { ...range })
  return (
    <Loading query={query}>
      {(d) => {
        const stages = [
          { label: 'Sent', value: d.total_sent },
          { label: 'Accepted', value: d.accepted },
          { label: 'Converted to invoice', value: d.converted_to_invoice },
        ]
        return (
          <div className="report-body">
            <div className="estimate-headline">
              <div>
                <div className="stat-label">Conversion rate</div>
                <div className="hero-figure">{d.conversion_rate_percent.toFixed(1)}%</div>
                <div className="stat-hint">accepted ÷ sent</div>
              </div>
              <div>
                <div className="stat-label">Avg days to accept</div>
                <div className="stat-value">{d.avg_days_to_accept === null ? '—' : d.avg_days_to_accept.toFixed(1)}</div>
              </div>
              <div>
                <div className="stat-label">Accepted value</div>
                <div className="stat-value">{formatINR(d.total_value_paise)}</div>
              </div>
            </div>
            <section className="card" aria-labelledby="funnel-title">
              <h2 id="funnel-title">Funnel</h2>
              <ol className="funnel">
                {stages.map((s) => (
                  <li key={s.label}>
                    <span className="funnel-label">{s.label}</span>
                    <span className="funnel-track" aria-hidden="true">
                      <span className="funnel-bar" style={{ width: `${d.total_sent ? (s.value / d.total_sent) * 100 : 0}%` }} />
                    </span>
                    <span className="funnel-value">{s.value}</span>
                  </li>
                ))}
              </ol>
              <p className="muted small">
                Also: {d.rejected} rejected · {d.pending} awaiting a reply · {d.expired} expired
              </p>
            </section>
            {d.estimates.length === 0 ? (
              <p className="empty-state">No estimates were sent in this period</p>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Estimate</th>
                      <th>Party</th>
                      <th>Sent</th>
                      <th>Status</th>
                      <th className="num">Total</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.estimates.map((e) => (
                      <tr key={e.id}>
                        <td>
                          <Link to={`/estimates/${e.id}`}>{e.estimate_number}</Link>
                        </td>
                        <td>{e.party_name || '—'}</td>
                        <td>{formatDate(e.sent_date)}</td>
                        <td>
                          <EstimateStatusBadge status={e.status} />
                        </td>
                        <td className="num">
                          {e.currency === 'INR' ? formatINR(e.total_paise) : `${e.currency} ${(e.total_paise / 100).toFixed(2)}`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )
      }}
    </Loading>
  )
}

// --- page --------------------------------------------------------------------------------------------

export default function ReportsPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const tab = (TABS.find((t) => t.value === searchParams.get('tab'))?.value ?? 'pl') as Tab
  const [preset, setPreset] = useState<Preset>(DEFAULT_PRESET)
  const [custom, setCustom] = useState<Range>(() => presetRange(DEFAULT_PRESET))
  const [partyId, setPartyId] = useState(searchParams.get('party_id') ?? '')
  const [exporting, setExporting] = useState<'csv' | 'pdf' | null>(null)
  const [exportError, setExportError] = useState<string | null>(null)

  const customInvalid = preset === 'custom' && (!custom.date_from || !custom.date_to || custom.date_from > custom.date_to)
  const range: Range = preset === 'custom' ? custom : presetRange(preset)
  const current = TABS.find((t) => t.value === tab)!
  const fyLabel =
    preset === 'this_fy' ? currentFiscalYear().label : preset === 'last_fy' ? lastFiscalYear().label : null

  const exportParams = (): ReportParams => {
    if (tab === 'receivables' || tab === 'payables') return { as_of: asOf(range) }
    if (tab === 'party') return { ...range, party_id: partyId }
    return { ...range }
  }
  const onExport = async (format: 'csv' | 'pdf') => {
    setExporting(format)
    setExportError(null)
    try {
      if (current.report) await exportReport(current.report, format, exportParams())
    } catch (error) {
      setExportError(errorMessage(error))
    } finally {
      setExporting(null)
    }
  }
  const exportDisabled = !!exporting || customInvalid || (tab === 'party' && !partyId)

  return (
    <>
      <Topbar
        title="Reports"
        subtitle={
          current.report
            ? `${formatDate(range.date_from)} – ${formatDate(range.date_to)}${fyLabel ? ` · ${fyLabel}` : ''} · INR invoices only`
            : 'As of today · all time · INR invoices only'
        }
        actions={
          current.report && (
          <div className="report-export">
            <button type="button" className="btn-secondary" disabled={exportDisabled} onClick={() => onExport('csv')}>
              {exporting === 'csv' ? 'Exporting…' : 'Export CSV'}
            </button>
            <button type="button" className="btn-secondary" disabled={exportDisabled} onClick={() => onExport('pdf')}>
              {exporting === 'pdf' ? 'Exporting…' : 'Export PDF'}
            </button>
          </div>
          )
        }
      />
      {exportError && <p className="form-error">{exportError}</p>}

      {current.report && (
        <div className="report-controls">
          <div className="flat-tabs flat-tabs-sm report-presets" role="group" aria-label="Period">
            {PRESETS.map((p) => (
              <button
                key={p.value}
                type="button"
                aria-pressed={preset === p.value}
                className={preset === p.value ? 'active' : undefined}
                onClick={() => {
                  if (p.value === 'custom' && preset !== 'custom') setCustom(range)
                  setPreset(p.value)
                }}
              >
                {p.label}
              </button>
            ))}
          </div>
          {preset === 'custom' && (
            <div className="report-custom-dates">
              <label>
                From
                <input type="date" value={custom.date_from} onChange={(e) => setCustom((c) => ({ ...c, date_from: e.target.value }))} />
              </label>
              <label>
                To
                <input type="date" value={custom.date_to} onChange={(e) => setCustom((c) => ({ ...c, date_to: e.target.value }))} />
              </label>
              {customInvalid && <span className="form-error small">Choose a start date on or before the end date.</span>}
            </div>
          )}
        </div>
      )}

      <div className="flat-tabs report-tabs" role="tablist" aria-label="Report">
        {TABS.map((t) => (
          <button
            key={t.value}
            type="button"
            role="tab"
            aria-selected={tab === t.value}
            className={tab === t.value ? 'active' : undefined}
            onClick={() => setSearchParams({ tab: t.value }, { replace: true })}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div role="tabpanel" aria-label={current.label}>
        {tab === 'health' ? (
          <HealthTab />
        ) : tab === 'clients' ? (
          <ClientsTab />
        ) : tab === 'alerts' ? (
          <AlertsTab />
        ) : tab === 'goals' ? (
          <GoalsTab />
        ) : customInvalid ? (
          <div className="ui-card"><EmptyState icon={CalendarRange} title="Pick a valid date range" body="The start date must be on or before the end date." /></div>
        ) : tab === 'pl' ? (
          <PLTab range={range} />
        ) : tab === 'cash-flow' ? (
          <CashFlowTab range={range} />
        ) : tab === 'receivables' ? (
          <AgingTab range={range} kind="receivables" />
        ) : tab === 'payables' ? (
          <AgingTab range={range} kind="payables" />
        ) : tab === 'gst' ? (
          <GstTab range={range} />
        ) : tab === 'party' ? (
          <PartyTab range={range} partyId={partyId} setPartyId={setPartyId} />
        ) : (
          <EstimatesTab range={range} />
        )}
      </div>
    </>
  )
}
