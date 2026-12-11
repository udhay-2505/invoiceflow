import { lazy, Suspense, useState } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { useMe } from '../../hooks/useAuth'
import { useExpenseSummary } from '../../hooks/useExpenses'
import { useDashboardKpis, useDashboardSummary, useDeadlineAlerts, useRecentPayments } from '../../hooks/useDashboard'
import type { DeadlineAlert } from '../../types/api'
import { useDismissAlert } from '../../hooks/useAlerts'
import type { BusinessAlert, DashboardKpis, GoalProgress } from '../../types/reports'
import { formatDate } from '../../utils/dates'
import { formatINR, formatINRFromDecimal } from '../../utils/money'
import { DirectionBadge } from '../invoices/components'
import { PAYMENT_METHOD_LABELS } from '../invoices/format'
import { alertLink, GOAL_STATUS, SEVERITY } from '../reports/goalLabels'
import { GoalBar } from '../reports/GoalBar'

// Recharts is large; load it only when the dashboard is shown.
const ActivityChart = lazy(() =>
  import('./ActivityChart').then((m) => ({ default: m.ActivityChart })),
)

const ALERT_ROWS = 10

function money(amount: string | undefined): string {
  if (amount === undefined) return '—'
  try {
    return formatINRFromDecimal(amount)
  } catch {
    return amount
  }
}

function StatCard({ label, value, hint, tone }: { label: string; value: string; hint: string; tone?: 'alert' }) {
  return (
    <div className={`stat-card${tone ? ` stat-card-${tone}` : ''}`}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      <div className="stat-hint">{hint}</div>
    </div>
  )
}

function paise(value: number | undefined): string {
  return value === undefined ? '—' : formatINR(value)
}

function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? '' : 's'}`
}

/** Revenue % change vs last month: arrow + text, never colour alone. */
function ChangeBadge({ percent }: { percent: number | null }) {
  if (percent === null) return <span className="stat-hint">No revenue last month to compare</span>
  if (percent === 0) return <span className="change-badge change-flat">Same as last month</span>
  const up = percent > 0
  return (
    <span className={`change-badge ${up ? 'change-up' : 'change-down'}`}>
      <span aria-hidden="true">{up ? '▲' : '▼'}</span> {Math.abs(percent).toFixed(1)}% {up ? 'up' : 'down'} vs last month
    </span>
  )
}

/** Phase 17A: six headline KPIs (3×2). */
function KpiGrid({ k }: { k: DashboardKpis | undefined }) {
  return (
    <div className="kpi-grid">
      <div className="stat-card">
        <div className="stat-label">Revenue This Month</div>
        <div className="stat-value">{paise(k?.revenue_this_month_paise)}</div>
        {k ? <ChangeBadge percent={k.revenue_change_percent} /> : <div className="stat-hint">—</div>}
        {k && k.revenue_change_percent !== null && (
          <div className="stat-hint">Last month {formatINR(k.revenue_last_month_paise)}</div>
        )}
      </div>
      <StatCard
        label="Outstanding Receivables"
        value={paise(k?.outstanding_receivables_paise)}
        hint={k ? `${plural(k.outstanding_receivables_count, 'invoice')} to collect` : '—'}
      />
      <StatCard
        label="Overdue"
        value={paise(k?.overdue_paise)}
        hint={
          k
            ? k.overdue_count
              ? `${plural(k.overdue_count, 'invoice')} · avg ${k.overdue_avg_days.toFixed(0)} days overdue`
              : 'Nothing overdue'
            : '—'
        }
        tone={k?.overdue_count ? 'alert' : undefined}
      />
      <StatCard label="Collected This Week" value={paise(k?.collected_this_week_paise)} hint="Payments received since Monday" />
      <StatCard label="Payables Due This Week" value={paise(k?.payables_due_this_week_paise)} hint="Supplier bills due Mon–Sun" />
      <StatCard
        label="Estimate Conversion (30 days)"
        value={k ? `${k.estimate_conversion_rate_30d.toFixed(1)}%` : '—'}
        hint={k ? `of ${plural(k.estimates_sent_30d, 'estimate')} sent` : '—'}
      />
    </div>
  )
}

/** Top 3 active alerts (Phase 17D). Dismissing is optimistic and stored server-side. */
function AlertStrip({ alerts }: { alerts: BusinessAlert[] }) {
  const dismiss = useDismissAlert()
  if (alerts.length === 0) return null
  return (
    <section className="card-wide kpi-alerts-wrap" aria-labelledby="dashboard-alerts">
      <div className="section-header">
        <h2 id="dashboard-alerts" className="sr-only">
          Alerts
        </h2>
        <Link to="/reports?tab=alerts" className="small kpi-alerts-all">
          View all alerts →
        </Link>
      </div>
      <ul className="kpi-alerts">
        {alerts.map((a) => {
          const link = alertLink(a)
          return (
            <li key={a.id} className={`kpi-alert kpi-alert-${a.severity}`}>
              <span className="kpi-alert-severity">
                <span aria-hidden="true">{SEVERITY[a.severity].icon}</span> {SEVERITY[a.severity].label}
              </span>
              <span className="kpi-alert-message">{link ? <Link to={link}>{a.title}</Link> : a.title}</span>
              <button
                type="button"
                className="btn-link kpi-alert-dismiss"
                aria-label={`Dismiss: ${a.title}`}
                onClick={() => dismiss.mutate(a.id)}
              >
                ✕
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}

const DASHBOARD_GOALS = 3

/** Up to 3 active goals as slim progress bars (Phase 17D). */
function GoalWidget({ goals }: { goals: GoalProgress[] }) {
  if (goals.length === 0) return null
  return (
    <section className="card card-wide goal-widget" aria-labelledby="dashboard-goals">
      <div className="section-header">
        <h2 id="dashboard-goals">Goals</h2>
        <Link to="/reports?tab=goals" className="small">
          Manage Goals
        </Link>
      </div>
      <ul className="goal-widget-list">
        {goals.slice(0, DASHBOARD_GOALS).map((g) => (
          <li key={g.goal_id}>
            <div className="goal-widget-head">
              <span>{g.label}</span>
              <span className="muted small">
                {g.progress_percent}% · {GOAL_STATUS[g.status].label}
              </span>
            </div>
            <GoalBar goal={g} />
          </li>
        ))}
      </ul>
    </section>
  )
}

/** Phase 16: this month's expenses vs last month, and the top category. */
function ExpensesRow() {
  const { data, isError } = useExpenseSummary()
  if (isError) return null
  const thisMonth = data ? Number(data.total_this_month) : undefined
  const lastMonth = data ? Number(data.total_last_month) : undefined
  let change: { text: string; tone: 'up' | 'down' | 'flat' } = {
    text: 'No expenses last month',
    tone: 'flat',
  }
  if (thisMonth !== undefined && lastMonth !== undefined && lastMonth > 0) {
    const pct = Math.round(((thisMonth - lastMonth) / lastMonth) * 100)
    change =
      pct === 0
        ? { text: 'Same as last month', tone: 'flat' }
        : {
            text: `${pct > 0 ? '▲' : '▼'} ${Math.abs(pct)}% vs last month (${money(data?.total_last_month)})`,
            tone: pct > 0 ? 'up' : 'down',
          }
  }
  const top = data?.by_category[0]
  return (
    <>
      <h2 className="stat-row-title">
        Expenses{' '}
        <Link to="/expenses" className="small">
          View all
        </Link>
      </h2>
      <div className="stat-row">
        <div className="stat-card">
          <div className="stat-label">Expenses This Month</div>
          <div className="stat-value">{money(data?.total_this_month)}</div>
          <div className={`stat-hint${change.tone !== 'flat' ? ` stat-change-${change.tone}` : ''}`}>{change.text}</div>
        </div>
        <StatCard
          label="Top Category This Month"
          value={top ? top.label : '—'}
          hint={
            top ? `${money(top.total)} · ${top.count} expense${top.count === 1 ? '' : 's'}` : 'No expenses this month'
          }
        />
      </div>
    </>
  )
}

function AlertRow({ alert }: { alert: DeadlineAlert }) {
  const when =
    alert.timing_status === 'overdue'
      ? `${alert.days_overdue}d overdue`
      : alert.days_until_due === 0
        ? 'Due today'
        : `Due in ${alert.days_until_due}d`
  return (
    <li>
      <Link to={`/invoices/${alert.id}`} className="alert-row">
        <span className="alert-main">
          <span className="alert-party">{alert.party?.display_name ?? '—'}</span>
          <span className="muted small">
            {alert.invoice_number || '(no number)'} · due {formatDate(alert.due_date)}
          </span>
        </span>
        <DirectionBadge direction={alert.direction} />
        <span className="alert-amount">{money(alert.outstanding)}</span>
        <span className={`alert-when alert-when-${alert.timing_status}`}>{when}</span>
      </Link>
    </li>
  )
}

function NeedsAttention({ overdueCount, dueSoonCount }: { overdueCount?: number; dueSoonCount?: number }) {
  const [tab, setTab] = useState<'overdue' | 'due_soon'>('overdue')
  const { data, isPending, isError, error } = useDeadlineAlerts()
  const rows = (data ?? []).filter((a) => a.timing_status === tab).slice(0, ALERT_ROWS)

  return (
    <section className="card card-wide" aria-labelledby="attention-title">
      <div className="section-header">
        <h2 id="attention-title">Needs Attention</h2>
        <div className="segmented" role="tablist" aria-label="Alert type">
          <button type="button" role="tab" aria-selected={tab === 'overdue'} aria-pressed={tab === 'overdue'} onClick={() => setTab('overdue')}>
            Overdue{overdueCount !== undefined && ` (${overdueCount})`}
          </button>
          <button type="button" role="tab" aria-selected={tab === 'due_soon'} aria-pressed={tab === 'due_soon'} onClick={() => setTab('due_soon')}>
            Due Soon{dueSoonCount !== undefined && ` (${dueSoonCount})`}
          </button>
        </div>
      </div>
      {isPending ? (
        <p className="muted">Loading…</p>
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : rows.length === 0 ? (
        <p className="empty-state">{tab === 'overdue' ? 'No overdue invoices' : 'No invoices due soon'}</p>
      ) : (
        <>
          <ul className="alert-list" role="tabpanel">
            {rows.map((a) => (
              <AlertRow key={a.id} alert={a} />
            ))}
          </ul>
          <Link to={`/invoices?status=${tab}`} className="small view-all">
            View all {tab === 'overdue' ? 'overdue' : 'due soon'} invoices →
          </Link>
        </>
      )}
    </section>
  )
}

function RecentPayments() {
  const { data, isPending, isError, error } = useRecentPayments()
  return (
    <section className="card card-wide" aria-labelledby="recent-title">
      <h2 id="recent-title">Recent payments</h2>
      {isPending ? (
        <p className="muted">Loading…</p>
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : data.length === 0 ? (
        <p className="empty-state">No payments yet</p>
      ) : (
        <ul className="alert-list">
          {data.map((p) => (
            <li key={p.id}>
              <Link to={`/invoices/${p.invoice.id}`} className="alert-row">
                <span className="alert-main">
                  <span className="alert-party">{p.party?.display_name ?? '—'}</span>
                  <span className="muted small">
                    {p.invoice.invoice_number || '(no number)'} · {PAYMENT_METHOD_LABELS[p.method]}
                  </span>
                </span>
                <span className="muted small">{p.invoice.direction === 'incoming' ? 'Received' : 'Paid out'}</span>
                <span className="alert-amount">{money(p.amount)}</span>
                <span className="alert-when muted">{formatDate(p.payment_date)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

export default function DashboardPage() {
  const { data: user } = useMe()
  const { data: s } = useDashboardSummary()
  const { data: k, isPending, isError, error } = useDashboardKpis()

  return (
    <>
      <div className="page-header">
        <div>
          <h1>Dashboard</h1>
          <p className="muted small">
            {user?.workspace.name}
            {s && ` · ${s.invoices_this_month} invoice${s.invoices_this_month === 1 ? '' : 's'} added this month`}
          </p>
        </div>
        <Link to="/invoices" className="btn-secondary">
          View invoices
        </Link>
      </div>

      {isError && <p className="form-error">{errorMessage(error)}</p>}

      <div className="dashboard-grid" aria-busy={isPending}>
        <KpiGrid k={k} />
        {k && <GoalWidget goals={k.goals} />}
        {k && <AlertStrip alerts={k.alerts} />}

        <ExpensesRow />

        <Suspense
          fallback={
            <section className="card card-wide chart-card">
              <h2>Financial activity</h2>
              <div className="chart-area chart-skeleton" role="status" aria-label="Loading chart" />
            </section>
          }
        >
          <ActivityChart />
        </Suspense>

        <NeedsAttention
          overdueCount={s ? s.overdue.incoming_count + s.overdue.outgoing_count : undefined}
          dueSoonCount={s ? s.due_soon.incoming_count + s.due_soon.outgoing_count : undefined}
        />

        <RecentPayments />
      </div>
    </>
  )
}
