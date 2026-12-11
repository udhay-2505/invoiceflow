import { lazy, Suspense, useState } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { useMe } from '../../hooks/useAuth'
import { useExpenseSummary } from '../../hooks/useExpenses'
import { useDashboardSummary, useDeadlineAlerts, useRecentPayments } from '../../hooks/useDashboard'
import type { DeadlineAlert } from '../../types/api'
import { formatDate } from '../../utils/dates'
import { formatINRFromDecimal } from '../../utils/money'
import { DirectionBadge } from '../invoices/components'
import { PAYMENT_METHOD_LABELS } from '../invoices/format'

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
  const { data: s, isPending, isError, error } = useDashboardSummary()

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
        <h2 className="stat-row-title">Receivables</h2>
        <div className="stat-row">
          <StatCard label="Total Invoiced" value={money(s?.receivables.total_invoiced)} hint="Incoming invoices" />
          <StatCard label="Total Received" value={money(s?.receivables.total_received)} hint="Payments from customers" />
          <StatCard label="Outstanding" value={money(s?.receivables.outstanding)} hint="Still to collect" />
        </div>

        <h2 className="stat-row-title">Payables</h2>
        <div className="stat-row">
          <StatCard label="Total Invoiced" value={money(s?.payables.total_invoiced)} hint="Outgoing invoices" />
          <StatCard label="Total Paid Out" value={money(s?.payables.total_paid)} hint="Payments to suppliers" />
          <StatCard label="Outstanding" value={money(s?.payables.outstanding)} hint="Still to pay" />
        </div>

        <ExpensesRow />

        <div className="split-row">
          <section className="card" aria-labelledby="overdue-title">
            <h2 id="overdue-title">Overdue</h2>
            <dl className="mini-stats">
              <div>
                <dt>Receivable</dt>
                <dd className={s?.overdue.incoming_count ? 'mini-alert' : undefined}>
                  {money(s?.overdue.incoming_amount)}
                </dd>
                <dd className="muted small">
                  {s ? `${s.overdue.incoming_count} invoice${s.overdue.incoming_count === 1 ? '' : 's'}` : '—'}
                </dd>
              </div>
              <div>
                <dt>Payable</dt>
                <dd className={s?.overdue.outgoing_count ? 'mini-alert' : undefined}>
                  {money(s?.overdue.outgoing_amount)}
                </dd>
                <dd className="muted small">
                  {s ? `${s.overdue.outgoing_count} invoice${s.overdue.outgoing_count === 1 ? '' : 's'}` : '—'}
                </dd>
              </div>
            </dl>
          </section>
          <section className="card" aria-labelledby="duesoon-title">
            <h2 id="duesoon-title">Due Soon</h2>
            <dl className="mini-stats">
              <div>
                <dt>Receivable</dt>
                <dd>{s ? s.due_soon.incoming_count : '—'}</dd>
                <dd className="muted small">invoices to collect</dd>
              </div>
              <div>
                <dt>Payable</dt>
                <dd>{s ? s.due_soon.outgoing_count : '—'}</dd>
                <dd className="muted small">invoices to pay</dd>
              </div>
            </dl>
            <p className="muted small">Within the workspace reminder window ({user?.workspace.reminder_window_days ?? 7} days).</p>
          </section>
        </div>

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
