import { ChevronLeft, ChevronRight } from 'lucide-react'
import { useState } from 'react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipContentProps, type TooltipValueType } from 'recharts'
import { errorMessage } from '../../api/client'
import { AXIS_TICK, axisINR, CHART_COLORS, useMountAnimation } from '../../components/charts/chartKit'
import { Card, CardHeader } from '../../components/ui/Card'
import { useActivityChart } from '../../hooks/useDashboard'
import type { ChartView } from '../../types/api'
import { formatINR } from '../../utils/money'

const VIEWS: { value: ChartView; label: string }[] = [
  { value: 'weekly', label: 'Week' },
  { value: 'monthly', label: 'Month' },
  { value: 'yearly', label: 'Year' },
]

/** Exact paise from an API decimal string ("1234.50" -> 123450). */
function toPaise(amount: string): number {
  const m = /^(\d+)(?:\.(\d{1,2}))?$/.exec(amount)
  return m ? Number(m[1]) * 100 + Number((m[2] ?? '').padEnd(2, '0')) : 0
}

interface Row {
  label: string
  income: number
  expense: number
}

function ChartTooltip({ active, payload, label }: TooltipContentProps<TooltipValueType, string | number>) {
  if (!active || !payload?.length) return null
  const row = payload[0].payload as Row
  return (
    <div className="chart-tooltip" role="status">
      <div className="chart-tooltip-title">{label}</div>
      <div className="chart-tooltip-row">
        <span className="swatch swatch-primary" aria-hidden="true" />
        Money in <strong>{formatINR(row.income)}</strong>
      </div>
      <div className="chart-tooltip-row">
        <span className="swatch swatch-secondary" aria-hidden="true" />
        Money out <strong>{formatINR(row.expense)}</strong>
      </div>
    </div>
  )
}

/**
 * Financial activity: money received (incoming invoices) and paid (outgoing) per day or
 * month, from recorded payments. Navy = in, light blue = out; legend and table view, so
 * identity never rests on colour alone.
 */
export function ActivityChart() {
  const [view, setView] = useState<ChartView>('yearly')
  const [period, setPeriod] = useState(0)
  const [showTable, setShowTable] = useState(false)
  const { data, isPending, isError, error, isFetching } = useActivityChart(view, period)
  const animation = useMountAnimation()

  const rows: Row[] =
    data?.labels.map((label, i) => ({ label, income: toPaise(data.income[i]), expense: toPaise(data.expense[i]) })) ?? []
  const totalIn = rows.reduce((sum, r) => sum + r.income, 0)
  const totalOut = rows.reduce((sum, r) => sum + r.expense, 0)
  const empty = !!data && totalIn === 0 && totalOut === 0

  return (
    <Card className="dash-chart" aria-labelledby="activity-title">
      <CardHeader
        titleId="activity-title"
        title="Financial activity"
        subtitle="Money in vs out, by date paid"
        flush
        actions={
          <div className="flat-tabs flat-tabs-sm" role="group" aria-label="Chart view">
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
        }
      />
      <div className="dash-chart-toolbar">
        <div className="dash-chart-legend">
          <span>
            <span className="swatch swatch-primary" aria-hidden="true" /> In {data && <strong>{formatINR(totalIn)}</strong>}
          </span>
          <span>
            <span className="swatch swatch-secondary" aria-hidden="true" /> Out {data && <strong>{formatINR(totalOut)}</strong>}
          </span>
        </div>
        <div className="dash-chart-nav">
          <button type="button" className="ui-btn-icon" aria-label="Previous period" onClick={() => setPeriod((p) => p - 1)}>
            <ChevronLeft size={14} aria-hidden="true" />
          </button>
          <span className="dash-chart-period" aria-live="polite">
            {data?.period_label ?? '…'}
          </span>
          <button type="button" className="ui-btn-icon" aria-label="Next period" onClick={() => setPeriod((p) => p + 1)} disabled={period >= 0}>
            <ChevronRight size={14} aria-hidden="true" />
          </button>
          <button type="button" className="btn-link dash-chart-table-toggle" onClick={() => setShowTable((s) => !s)}>
            {showTable ? 'Chart' : 'Table'}
          </button>
        </div>
      </div>
      <div className={`dash-chart-area${isFetching && !isPending ? ' is-refreshing' : ''}`}>
        {isPending ? (
          <div className="ui-skeleton dash-chart-skeleton" role="status" aria-label="Loading chart" />
        ) : isError ? (
          <p className="form-error">{errorMessage(error)}</p>
        ) : empty ? (
          <div className="dash-chart-empty">No payment activity for this period</div>
        ) : showTable ? (
          <div className="table-wrap dash-chart-table">
            <table className="ui-table">
              <caption className="sr-only">Money in and out, {data.period_label}</caption>
              <thead>
                <tr>
                  <th>{view === 'yearly' ? 'Month' : 'Day'}</th>
                  <th className="num">Money in</th>
                  <th className="num">Money out</th>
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
            <BarChart data={rows} barGap={2} barCategoryGap="24%" margin={{ top: 8, right: 4, left: 0, bottom: 0 }}>
              <CartesianGrid vertical={false} stroke={CHART_COLORS.grid} />
              <XAxis dataKey="label" tickLine={false} axisLine={{ stroke: CHART_COLORS.grid }} tick={AXIS_TICK} interval="preserveStartEnd" minTickGap={6} />
              <YAxis tickFormatter={axisINR} tickLine={false} axisLine={false} tick={AXIS_TICK} width={52} allowDecimals={false} />
              <Tooltip content={ChartTooltip} cursor={{ fill: 'var(--color-bg-hover)' }} isAnimationActive={false} />
              <Bar dataKey="income" name="Money in" fill={CHART_COLORS.primary} radius={[4, 4, 0, 0]} maxBarSize={18} {...animation} />
              <Bar dataKey="expense" name="Money out" fill={CHART_COLORS.secondary} radius={[4, 4, 0, 0]} maxBarSize={18} {...animation} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </Card>
  )
}
