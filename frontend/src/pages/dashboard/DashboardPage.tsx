import { AlertTriangle, Bell, FileText, Plus, X } from 'lucide-react'
import { lazy, Suspense, useState } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { Topbar } from '../../components/layout/Topbar'
import { DirectionTag, PaymentBadge } from '../../components/ui/Badge'
import { ButtonLink } from '../../components/ui/Button'
import { Card, CardHeader } from '../../components/ui/Card'
import { EmptyState } from '../../components/ui/EmptyState'
import { Skeleton, SkeletonKpi, SkeletonRows } from '../../components/ui/Skeleton'
import { useDismissAlert, useAlerts } from '../../hooks/useAlerts'
import { useMe } from '../../hooks/useAuth'
import { useDashboardKpis, useDashboardSummary, useDeadlineAlerts } from '../../hooks/useDashboard'
import { useExpenseSummary } from '../../hooks/useExpenses'
import { useInvoices } from '../../hooks/useInvoices'
import type { BusinessAlert, DashboardKpis, DashboardPeriod, GoalProgress } from '../../types/reports'
import { formatDate, formatMoney } from '../../utils/format'
import { formatINR } from '../../utils/money'
import { timingHint, todayInTimezone } from '../invoices/format'
import { GoalBar } from '../reports/GoalBar'
import { alertLink, GOAL_STATUS } from '../reports/goalLabels'
import { CountUp } from './CountUp'
import '../../styles/pages/dashboard.css'

// Recharts is large: load it only when the dashboard is shown.
const ActivityChart = lazy(() => import('./ActivityChart').then((m) => ({ default: m.ActivityChart })))
const RevenueTrendChart = lazy(() => import('./RevenueTrendChart').then((m) => ({ default: m.RevenueTrendChart })))

const RECENT_INVOICES = 5
const ALERTS_SHOWN = 4
const GOALS_SHOWN = 3

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

// ---------------------------------------------------------------- period selector

const PERIOD_OPTIONS: { value: DashboardPeriod; label: string }[] = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
  { value: 'yearly', label: 'Yearly' },
  { value: 'fiscal_year', label: 'Fiscal year' },
]
const PERIOD_STORAGE_KEY = 'dashboard_period'

function storedPeriod(): DashboardPeriod {
  try {
    const value = localStorage.getItem(PERIOD_STORAGE_KEY)
    if (PERIOD_OPTIONS.some((o) => o.value === value)) return value as DashboardPeriod
  } catch {
    // storage unavailable: use the default
  }
  return 'monthly'
}

function storePeriod(period: DashboardPeriod) {
  try {
    localStorage.setItem(PERIOD_STORAGE_KEY, period)
  } catch {
    // storage unavailable: the choice lasts until the page is left
  }
}

function PeriodTabs({ value, onChange }: { value: DashboardPeriod; onChange: (p: DashboardPeriod) => void }) {
  return (
    <div className="flat-tabs" role="group" aria-label="Dashboard period">
      {PERIOD_OPTIONS.map((o) => (
        <button key={o.value} type="button" aria-pressed={value === o.value} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  )
}

// ---------------------------------------------------------------- attention bar

/** Overdue and due-today summary; hidden when nothing needs attention. */
function AttentionBar() {
  const { data: summary } = useDashboardSummary()
  const { data: deadlines } = useDeadlineAlerts()
  if (!summary) return null
  const overdue = summary.overdue.incoming_count + summary.overdue.outgoing_count
  const dueToday = (deadlines ?? []).filter((d) => d.timing_status === 'due_soon' && d.days_until_due === 0).length
  if (overdue === 0 && dueToday === 0) return null
  const parts = [
    overdue > 0 ? `${plural(overdue, 'invoice')} overdue` : null,
    overdue > 0 && summary.overdue.incoming_count > 0 ? `${formatMoney(summary.overdue.incoming_amount)} at risk` : null,
    dueToday > 0 ? `${dueToday} due today` : null,
  ].filter(Boolean)
  return (
    <div className="attention-bar" role="status">
      <AlertTriangle size={14} aria-hidden="true" />
      <span>{parts.join(' · ')}</span>
      {overdue > 0 && (
        <>
          <span aria-hidden="true">·</span>
          <Link to="/invoices?status=overdue" className="attention-link">
            View overdue →
          </Link>
        </>
      )}
    </div>
  )
}

// ---------------------------------------------------------------- KPI grid

type Trend = { direction: 'up' | 'down' | 'flat'; text: string }

function KpiTile({
  label,
  value,
  format,
  animate,
  onCounted,
  danger = false,
  trend,
  sub,
}: {
  label: string
  value: number
  format: (n: number) => string
  animate: boolean
  onCounted: () => void
  danger?: boolean
  trend?: Trend
  sub?: string
}) {
  return (
    <div className="ui-card ui-card-pad kpi-tile">
      <p className="kpi-label">{label}</p>
      <p className={`kpi-value${danger ? ' is-danger' : ''}`}>
        <CountUp value={value} format={format} animate={animate} onDone={onCounted} />
      </p>
      {trend && (
        <p className={`kpi-trend kpi-trend-${trend.direction}`}>
          <span aria-hidden="true">{trend.direction === 'up' ? '↑' : trend.direction === 'down' ? '↓' : '→'}</span> {trend.text}
        </p>
      )}
      {sub && <p className="kpi-sub">{sub}</p>}
    </div>
  )
}

const paise = (n: number) => formatINR(Math.round(n))
const percent = (n: number) => `${n.toFixed(1)}%`

function revenueTrend(k: DashboardKpis): Trend {
  const change = k.period_revenue_change_percent
  if (change === null) return { direction: 'flat', text: 'No revenue in the previous period' }
  if (change === 0) return { direction: 'flat', text: `No change ${k.comparison_label}` }
  return { direction: change > 0 ? 'up' : 'down', text: `${Math.abs(change).toFixed(1)}% ${k.comparison_label}` }
}

/** Six headline KPIs, 3×2. Revenue, Collected, Payables due and Estimate conversion follow
 * the selected period; Outstanding and Overdue are always as of today. Numbers count up
 * once, on the dashboard's first load. */
function KpiGrid({ k, loading }: { k: DashboardKpis | undefined; loading: boolean }) {
  const [counted, setCounted] = useState(false)
  if (loading || !k) {
    return (
      <div className="kpi-grid" role="status" aria-label="Loading figures">
        {Array.from({ length: 6 }, (_, i) => (
          <SkeletonKpi key={i} />
        ))}
      </div>
    )
  }
  const common = { animate: !counted, onCounted: () => setCounted(true) }
  const p = k.period_label
  return (
    <div className="kpi-grid">
      <KpiTile
        {...common}
        label={`Revenue · ${p}`}
        value={k.period_revenue_paise}
        format={paise}
        trend={revenueTrend(k)}
        sub={k.period_revenue_change_percent !== null ? `Previous: ${formatINR(k.previous_period_revenue_paise)}` : undefined}
      />
      <KpiTile
        {...common}
        label="Outstanding receivables · today"
        value={k.outstanding_receivables_paise}
        format={paise}
        sub={`${plural(k.outstanding_receivables_count, 'invoice')} to collect`}
      />
      <KpiTile
        {...common}
        label="Overdue · today"
        value={k.overdue_paise}
        format={paise}
        danger={k.overdue_count > 0}
        sub={k.overdue_count ? `${plural(k.overdue_count, 'invoice')} · avg ${k.overdue_avg_days.toFixed(0)} days late` : 'Nothing overdue'}
      />
      <KpiTile {...common} label={`Collected · ${p}`} value={k.period_collected_paise} format={paise} sub="Payments received from customers" />
      <KpiTile {...common} label={`Payables due · ${p}`} value={k.period_payables_due_paise} format={paise} sub="Unpaid supplier bills falling due" />
      <KpiTile
        {...common}
        label={`Estimate conversion · ${p}`}
        value={k.period_estimate_conversion_rate}
        format={percent}
        sub={`of ${plural(k.period_estimates_sent, 'estimate')} sent`}
      />
    </div>
  )
}

// ---------------------------------------------------------------- charts

function ChartFallback({ title }: { title: string }) {
  return (
    <Card className="dash-chart">
      <CardHeader title={title} flush />
      <div className="dash-chart-area">
        <div className="ui-skeleton dash-chart-skeleton" role="status" aria-label="Loading chart" />
      </div>
    </Card>
  )
}

// ---------------------------------------------------------------- recent invoices

function RecentInvoices() {
  const { data, isPending, isError, error } = useInvoices({ sort: '-invoice_date', page_size: RECENT_INVOICES })
  const today = todayInTimezone(useMe().data?.workspace.timezone)
  const rows = data?.data ?? []
  return (
    <Card aria-labelledby="recent-invoices-title">
      <CardHeader
        titleId="recent-invoices-title"
        title="Recent invoices"
        actions={
          <Link to="/invoices" className="card-link">
            View all
          </Link>
        }
      />
      {isError ? (
        <p className="form-error card-error">{errorMessage(error)}</p>
      ) : !isPending && rows.length === 0 ? (
        <EmptyState
          icon={FileText}
          title="No invoices yet"
          body="Create your first invoice or upload one."
          action={
            <ButtonLink to="/invoices/new" variant="primary" icon={<Plus size={14} aria-hidden="true" />}>
              Create invoice
            </ButtonLink>
          }
        />
      ) : (
        <div className="table-scroll">
          <table className="ui-table dash-table">
            <thead>
              <tr>
                <th>Invoice #</th>
                <th>Party</th>
                <th>Dir.</th>
                <th>Due</th>
                <th className="num">Total</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {isPending ? (
                <SkeletonRows rows={RECENT_INVOICES} columns={6} />
              ) : (
                rows.map((inv) => {
                  const hint = timingHint(inv, today)
                  return (
                    <tr key={inv.id}>
                      <td>
                        <Link to={`/invoices/${inv.id}`} className="row-link">
                          {inv.invoice_number || '(no number)'}
                        </Link>
                      </td>
                      <td className="cell-truncate">{inv.party?.display_name ?? '—'}</td>
                      <td>
                        <DirectionTag direction={inv.direction} />
                      </td>
                      <td>
                        <span className="cell-date">{formatDate(inv.due_date)}</span>
                        {hint && <span className={`cell-caption timing-${inv.timing_status}`}>{hint}</span>}
                      </td>
                      <td className="num">{formatMoney(inv.total, inv.currency)}</td>
                      <td>
                        <PaymentBadge status={inv.display_badge} />
                      </td>
                    </tr>
                  )
                })
              )}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}

// ---------------------------------------------------------------- alerts

const DOT: Record<BusinessAlert['severity'], string> = { critical: 'danger', warning: 'warning', info: 'info' }

function AlertsList() {
  const { data, isPending, isError, error } = useAlerts()
  const dismiss = useDismissAlert()
  const alerts = (data ?? []).slice(0, ALERTS_SHOWN)
  return (
    <Card aria-labelledby="dash-alerts-title">
      <CardHeader
        titleId="dash-alerts-title"
        title="Alerts"
        actions={
          <Link to="/reports?tab=alerts" className="card-link">
            View all
          </Link>
        }
      />
      {isPending ? (
        <ul className="dash-alerts" aria-hidden="true">
          {Array.from({ length: 3 }, (_, i) => (
            <li key={i} className="dash-alert">
              <span className="dash-alert-text">
                <Skeleton width="70%" height={12} />
                <Skeleton width="90%" height={10} />
              </span>
            </li>
          ))}
        </ul>
      ) : isError ? (
        <p className="form-error card-error">{errorMessage(error)}</p>
      ) : alerts.length === 0 ? (
        <EmptyState icon={Bell} title="No alerts" body="You're all caught up." />
      ) : (
        <ul className="dash-alerts">
          {alerts.map((a) => {
            const link = alertLink(a)
            return (
              <li key={a.id} className="dash-alert">
                <span className={`dash-alert-dot dot-${DOT[a.severity]}`} aria-hidden="true" />
                <span className="dash-alert-text">
                  <span className="dash-alert-title">
                    <span className="sr-only">{a.severity}: </span>
                    {link ? <Link to={link}>{a.title}</Link> : a.title}
                  </span>
                  {a.body && <span className="dash-alert-body">{a.body}</span>}
                </span>
                <button type="button" className="ui-btn-icon dash-alert-dismiss" aria-label={`Dismiss: ${a.title}`} onClick={() => dismiss.mutate(a.id)}>
                  <X size={13} aria-hidden="true" />
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </Card>
  )
}

// ---------------------------------------------------------------- goals & expenses

function GoalsCard({ goals }: { goals: GoalProgress[] }) {
  if (goals.length === 0) return null
  return (
    <Card aria-labelledby="dash-goals-title">
      <CardHeader
        titleId="dash-goals-title"
        title="Goals"
        actions={
          <Link to="/reports?tab=goals" className="card-link">
            Manage
          </Link>
        }
      />
      <ul className="dash-goals">
        {goals.slice(0, GOALS_SHOWN).map((g) => (
          <li key={g.goal_id}>
            <div className="dash-goal-head">
              <span>{g.label}</span>
              <span className="caption">
                {g.progress_percent}% · {GOAL_STATUS[g.status].label}
              </span>
            </div>
            <GoalBar goal={g} />
          </li>
        ))}
      </ul>
    </Card>
  )
}

function ExpensesCard() {
  const { data, isError } = useExpenseSummary()
  if (isError) return null
  const top = data?.by_category[0]
  return (
    <Card aria-labelledby="dash-expenses-title">
      <CardHeader
        titleId="dash-expenses-title"
        title="Expenses this month"
        actions={
          <Link to="/expenses" className="card-link">
            View all
          </Link>
        }
      />
      <div className="dash-expenses">
        <div>
          <p className="kpi-label">Spent</p>
          <p className="dash-expenses-value">{data ? formatMoney(data.total_this_month) : <Skeleton width={120} height={20} />}</p>
          <p className="kpi-sub">Last month {data ? formatMoney(data.total_last_month) : '—'}</p>
        </div>
        <div>
          <p className="kpi-label">Top category</p>
          <p className="dash-expenses-value">{data ? (top?.label ?? '—') : <Skeleton width={100} height={20} />}</p>
          <p className="kpi-sub">{top ? `${formatMoney(top.total)} · ${plural(top.count, 'expense')}` : 'No expenses this month'}</p>
        </div>
      </div>
    </Card>
  )
}

// ---------------------------------------------------------------- page

export default function DashboardPage() {
  const { data: user } = useMe()
  const { data: summary } = useDashboardSummary()
  const [period, setPeriod] = useState<DashboardPeriod>(storedPeriod)
  const { data: k, isPending, isError, error } = useDashboardKpis(period)
  const choosePeriod = (next: DashboardPeriod) => {
    setPeriod(next)
    storePeriod(next)
  }

  return (
    <div className="dashboard">
      <Topbar
        title="Dashboard"
        subtitle={
          summary
            ? `${user?.workspace.name ?? ''} · ${plural(summary.invoices_this_month, 'invoice')} added this month`
            : user?.workspace.name
        }
        actions={
          <ButtonLink to="/invoices/new" variant="primary" icon={<Plus size={14} aria-hidden="true" />}>
            Create invoice
          </ButtonLink>
        }
      />
      <AttentionBar />

      <div className="dashboard-body" aria-busy={isPending}>
        <PeriodTabs value={period} onChange={choosePeriod} />
        {isError && <p className="form-error">{errorMessage(error)}</p>}
        <KpiGrid k={k} loading={isPending} />

        <div className="dash-row dash-row-halves">
          <Suspense fallback={<ChartFallback title="Revenue trend" />}>
            <RevenueTrendChart />
          </Suspense>
          <Suspense fallback={<ChartFallback title="Financial activity" />}>
            <ActivityChart />
          </Suspense>
        </div>

        <div className="dash-row dash-row-split">
          <RecentInvoices />
          <AlertsList />
        </div>

        <div className={`dash-row${k && k.goals.length > 0 ? ' dash-row-halves' : ''}`}>
          {k && <GoalsCard goals={k.goals} />}
          <ExpensesCard />
        </div>
      </div>
    </div>
  )
}
