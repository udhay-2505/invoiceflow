/**
 * Charts for the Reports page (Recharts; loaded on demand). Money is integer paise.
 * Series colours are the dashboard's validated tokens: teal = money in / revenue,
 * orange = money out / costs. Aging uses a one-hue ordinal blue ramp (validated light and
 * dark), oldest = strongest, with grey for "no due date".
 */
import { useState } from 'react'
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipContentProps,
  type TooltipValueType,
} from 'recharts'
import type { AgingBucket } from '../../types/reports'
import { formatINR } from '../../utils/money'
import { AXIS_TICK, useMountAnimation } from '../../components/charts/chartKit'
import { AGING_COLORS, type MonthRow, type Series } from './chartTheme'

const COMPACT = new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 })

/** Axis ticks: ₹0, ₹500, ₹12K, ₹1.2L (Indian compact notation); negatives keep their sign. */
function axisINR(paise: number): string {
  const rupees = Math.abs(paise / 100)
  const text = rupees < 1000 ? `₹${Math.round(rupees)}` : `₹${COMPACT.format(rupees)}`
  return paise < 0 ? `-${text}` : text
}


function MonthTooltip({
  active,
  payload,
  label,
  series,
}: TooltipContentProps<TooltipValueType, string | number> & { series: Series[] }) {
  if (!active || !payload?.length) return null
  const row = payload[0].payload as MonthRow
  return (
    <div className="chart-tooltip" role="status">
      <div className="chart-tooltip-title">{label}</div>
      {series.map((s) => (
        <div className="chart-tooltip-row" key={s.key}>
          <span className={`swatch ${s.swatch}`} aria-hidden="true" />
          {s.name} <strong>{formatINR(Number(row[s.key]))}</strong>
        </div>
      ))}
    </div>
  )
}

/**
 * Monthly bars: one series (no legend: the title names it) or two grouped series (legend
 * with totals). Always offers a table view.
 */
export function MonthBars({
  title,
  subtitle,
  rows,
  series,
  emptyText,
}: {
  title: string
  subtitle?: string
  rows: MonthRow[]
  series: Series[]
  emptyText: string
}) {
  const [showTable, setShowTable] = useState(false)
  const animation = useMountAnimation()
  const totals = series.map((s) => rows.reduce((sum, r) => sum + Number(r[s.key]), 0))
  const empty = totals.every((t) => t === 0)
  const id = `chart-${title.replace(/\W+/g, '-').toLowerCase()}`

  return (
    <section className="card chart-card" aria-labelledby={id}>
      <div className="chart-header">
        <div>
          <h2 id={id}>{title}</h2>
          {subtitle && <p className="muted small">{subtitle}</p>}
        </div>
      </div>
      <div className="chart-legend">
        {series.length > 1 &&
          series.map((s, i) => (
            <span key={s.key}>
              <span className={`swatch ${s.swatch}`} aria-hidden="true" /> {s.name} <strong>{formatINR(totals[i])}</strong>
            </span>
          ))}
        {series.length === 1 && (
          <span>
            Total <strong>{formatINR(totals[0])}</strong>
          </span>
        )}
        <button type="button" className="btn-link small chart-table-toggle" onClick={() => setShowTable((s) => !s)}>
          {showTable ? 'Show chart' : 'Show as table'}
        </button>
      </div>
      <div className="chart-area">
        {empty ? (
          <div className="chart-empty">{emptyText}</div>
        ) : showTable ? (
          <div className="table-wrap chart-table">
            <table className="table">
              <caption className="sr-only">{title}</caption>
              <thead>
                <tr>
                  <th>Month</th>
                  {series.map((s) => (
                    <th key={s.key} className="num">
                      {s.name}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.label}>
                    <td>{r.label}</td>
                    {series.map((s) => (
                      <td key={s.key} className="num">
                        {formatINR(Number(r[s.key]))}
                      </td>
                    ))}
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
                tick={AXIS_TICK}
                interval="preserveStartEnd"
                minTickGap={8}
              />
              <YAxis
                tickFormatter={axisINR}
                tickLine={false}
                axisLine={false}
                tick={AXIS_TICK}
                width={60}
                allowDecimals={false}
              />
              <Tooltip
                content={(props) => <MonthTooltip {...props} series={series} />}
                cursor={{ fill: 'var(--chart-cursor)' }}
                isAnimationActive={false}
              />
              {series.map((s) => (
                <Bar
                  key={s.key}
                  dataKey={s.key}
                  name={s.name}
                  fill={s.color}
                  radius={[4, 4, 0, 0]}
                  maxBarSize={28}
                  {...animation}
                />
              ))}
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </section>
  )
}


function AgingTooltip({ active, payload }: TooltipContentProps<TooltipValueType, string | number>) {
  if (!active || !payload?.length) return null
  const bucket = payload[0].payload as AgingBucket
  return (
    <div className="chart-tooltip" role="status">
      <div className="chart-tooltip-title">{bucket.label}</div>
      <div className="chart-tooltip-row">
        <strong>{formatINR(bucket.total_paise)}</strong>
      </div>
      <div className="chart-tooltip-row">
        {bucket.count} invoice{bucket.count === 1 ? '' : 's'} · {bucket.percent_of_total.toFixed(1)}%
      </div>
    </div>
  )
}

/** Donut of outstanding amount per aging bucket. The table beside it is the legend
 *  (a swatch per row) and carries the exact figures. */
export function AgingDonut({ buckets, total }: { buckets: AgingBucket[]; total: number }) {
  const data = buckets.map((b, i) => ({ ...b, fill: AGING_COLORS[i] })).filter((b) => b.total_paise > 0)
  return (
    <div className="aging-donut" role="img" aria-label="Outstanding amount by aging bucket; figures in the table">
      <ResponsiveContainer width="100%" height="100%">
        <PieChart>
          <Pie
            data={data}
            dataKey="total_paise"
            nameKey="label"
            innerRadius="62%"
            outerRadius="92%"
            paddingAngle={data.length > 1 ? 1 : 0}
            stroke="var(--chart-surface)"
            strokeWidth={2}
            isAnimationActive={false}
          >
            {data.map((b) => (
              <Cell key={b.key} fill={b.fill} />
            ))}
          </Pie>
          <Tooltip content={AgingTooltip} isAnimationActive={false} />
        </PieChart>
      </ResponsiveContainer>
      <div className="aging-donut-center" aria-hidden="true">
        <span className="muted small">Outstanding</span>
        <strong>{formatINR(total)}</strong>
      </div>
    </div>
  )
}
