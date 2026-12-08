import { useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipContentProps,
  type TooltipValueType,
} from 'recharts'
import { errorMessage } from '../../api/client'
import { useActivityChart } from '../../hooks/useDashboard'
import type { ChartView } from '../../types/api'
import { formatINR } from '../../utils/money'

const VIEWS: { value: ChartView; label: string }[] = [
  { value: 'weekly', label: 'Weekly' },
  { value: 'monthly', label: 'Monthly' },
  { value: 'yearly', label: 'Yearly' },
]

/** Exact paise from an API decimal string ("1234.50" -> 123450). */
function toPaise(amount: string): number {
  const m = /^(\d+)(?:\.(\d{1,2}))?$/.exec(amount)
  return m ? Number(m[1]) * 100 + Number((m[2] ?? '').padEnd(2, '0')) : 0
}

const COMPACT = new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 })

/** Axis ticks: ₹0, ₹500, ₹12K, ₹1.2L, ₹3Cr (Indian compact notation). */
function axisINR(paise: number): string {
  const rupees = paise / 100
  return rupees < 1000 ? `₹${Math.round(rupees)}` : `₹${COMPACT.format(rupees)}`
}

interface Row {
  label: string
  income: number
  expense: number
}

function ChartTooltip({
  active,
  payload,
  label,
}: TooltipContentProps<TooltipValueType, string | number>) {
  if (!active || !payload?.length) return null
  const row = payload[0].payload as Row
  return (
    <div className="chart-tooltip" role="status">
      <div className="chart-tooltip-title">{label}</div>
      <div className="chart-tooltip-row">
        <span className="swatch swatch-in" aria-hidden="true" />
        Money In <strong>{formatINR(row.income)}</strong>
      </div>
      <div className="chart-tooltip-row">
        <span className="swatch swatch-out" aria-hidden="true" />
        Money Out <strong>{formatINR(row.expense)}</strong>
      </div>
    </div>
  )
}

/**
 * Financial activity: money received (incoming invoices) and paid (outgoing) per day or
 * month, from recorded payments. Colours are CSS variables validated for colour-blind
 * separation in both themes (teal in / orange out).
 */
export function ActivityChart() {
  const [view, setView] = useState<ChartView>('monthly')
  const [period, setPeriod] = useState(0)
  const [showTable, setShowTable] = useState(false)
  const { data, isPending, isError, error, isFetching } = useActivityChart(view, period)

  const rows: Row[] =
    data?.labels.map((label, i) => ({
      label,
      income: toPaise(data.income[i]),
      expense: toPaise(data.expense[i]),
    })) ?? []
  const totalIn = rows.reduce((sum, r) => sum + r.income, 0)
  const totalOut = rows.reduce((sum, r) => sum + r.expense, 0)
  const empty = !!data && totalIn === 0 && totalOut === 0

  return (
    <section className="card card-wide chart-card" aria-labelledby="activity-title">
      <div className="chart-header">
        <div>
          <h2 id="activity-title">Financial activity</h2>
          <p className="muted small">Payments recorded, by date paid</p>
        </div>
        <div className="segmented" role="group" aria-label="Chart view">
          {VIEWS.map((v) => (
            <button
              key={v.value}
              type="button"
              aria-pressed={view === v.value}
              onClick={() => {
                setView(v.value)
                setPeriod(0)
              }}
            >
              {v.label}
            </button>
          ))}
        </div>
      </div>

      <div className="chart-nav">
        <button type="button" className="btn-secondary btn-small" onClick={() => setPeriod((p) => p - 1)}>
          ← Previous
        </button>
        <span className="chart-period" aria-live="polite">
          {data?.period_label ?? '…'}
        </span>
        <button
          type="button"
          className="btn-secondary btn-small"
          onClick={() => setPeriod((p) => p + 1)}
          disabled={period >= 0}
        >
          Next →
        </button>
      </div>

      <div className="chart-legend" aria-hidden={empty}>
        <span>
          <span className="swatch swatch-in" aria-hidden="true" /> Money In{' '}
          {data && <strong>{formatINR(totalIn)}</strong>}
        </span>
        <span>
          <span className="swatch swatch-out" aria-hidden="true" /> Money Out{' '}
          {data && <strong>{formatINR(totalOut)}</strong>}
        </span>
        <button type="button" className="btn-link small chart-table-toggle" onClick={() => setShowTable((s) => !s)}>
          {showTable ? 'Show chart' : 'Show as table'}
        </button>
      </div>

      <div className="chart-area" style={{ opacity: isFetching && !isPending ? 0.6 : 1 }}>
        {isPending ? (
          <div className="chart-skeleton" aria-label="Loading chart" role="status">
            {Array.from({ length: 12 }, (_, i) => (
              <span key={i} style={{ height: `${25 + ((i * 37) % 60)}%` }} />
            ))}
          </div>
        ) : isError ? (
          <p className="form-error">{errorMessage(error)}</p>
        ) : empty ? (
          <div className="chart-empty">No payment activity for this period</div>
        ) : showTable ? (
          <div className="table-wrap chart-table">
            <table className="table">
              <caption className="sr-only">
                Money in and out, {data.period_label}
              </caption>
              <thead>
                <tr>
                  <th>{view === 'yearly' ? 'Month' : 'Day'}</th>
                  <th className="num">Money In</th>
                  <th className="num">Money Out</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.label}>
                    <td>{r.label}</td>
                    <td className="num">{formatINR(r.income)}</td>
                    <td className="num">{formatINR(r.expense)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={rows} barGap={2} barCategoryGap="20%" margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
              <CartesianGrid vertical={false} stroke="var(--chart-grid)" strokeWidth={1} />
              <XAxis
                dataKey="label"
                tickLine={false}
                axisLine={{ stroke: 'var(--chart-grid)' }}
                tick={{ fill: 'var(--chart-text)', fontSize: 12 }}
                interval="preserveStartEnd"
                minTickGap={8}
              />
              <YAxis
                tickFormatter={axisINR}
                tickLine={false}
                axisLine={false}
                tick={{ fill: 'var(--chart-text)', fontSize: 12 }}
                width={56}
                allowDecimals={false}
              />
              <Tooltip
                content={ChartTooltip}
                cursor={{ fill: 'var(--chart-cursor)' }}
                isAnimationActive={false}
              />
              <Bar
                dataKey="income"
                name="Money In"
                fill="var(--chart-in)"
                radius={[4, 4, 0, 0]}
                maxBarSize={24}
                isAnimationActive={false}
              />
              <Bar
                dataKey="expense"
                name="Money Out"
                fill="var(--chart-out)"
                radius={[4, 4, 0, 0]}
                maxBarSize={24}
                isAnimationActive={false}
              />
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </section>
  )
}
