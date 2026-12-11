/**
 * 90-day running balance (Recharts). The area is green above zero and red below it (one
 * gradient split at the zero line), a dashed line overlays a what-if scenario, dots mark
 * days with a significant movement and the lowest point is ringed.
 */
import { useId, useState } from 'react'
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceDot,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipContentProps,
  type TooltipValueType,
} from 'recharts'
import type { CashForecast } from '../../types/reports'
import { formatDate } from '../../utils/dates'
import { formatINR } from '../../utils/money'

const COMPACT = new Intl.NumberFormat('en-IN', { notation: 'compact', maximumFractionDigits: 1 })
const SHORT = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', timeZone: 'UTC' })
/** A day's movement is "significant" (gets a dot) at this share of the largest one. */
const SIGNIFICANT_SHARE = 0.1

function axisINR(paise: number): string {
  const rupees = Math.abs(paise / 100)
  const text = rupees < 1000 ? `₹${Math.round(rupees)}` : `₹${COMPACT.format(rupees)}`
  return paise < 0 ? `-${text}` : text
}

function shortDate(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  return SHORT.format(new Date(Date.UTC(y, m - 1, d)))
}

interface Row {
  date: string
  label: string
  balance: number
  scenario?: number
  inflows: number
  outflows: number
  net: number
  significant: boolean
}

function ForecastTooltip({ active, payload }: TooltipContentProps<TooltipValueType, string | number>) {
  if (!active || !payload?.length) return null
  const row = payload[0].payload as Row
  return (
    <div className="chart-tooltip" role="status">
      <div className="chart-tooltip-title">{formatDate(row.date)}</div>
      <div className="chart-tooltip-row">
        Balance <strong>{formatINR(row.balance)}</strong>
      </div>
      {row.scenario !== undefined && (
        <div className="chart-tooltip-row">
          <span className="swatch swatch-scenario" aria-hidden="true" />
          Scenario <strong>{formatINR(row.scenario)}</strong>
        </div>
      )}
      {(row.inflows > 0 || row.outflows > 0) && (
        <div className="chart-tooltip-row muted">
          +{formatINR(row.inflows)} in · −{formatINR(row.outflows)} out
        </div>
      )}
    </div>
  )
}

/** Where (0 = top, 1 = bottom) the zero line sits between `top` and `bottom`. */
function zeroOffset(top: number, bottom: number): number {
  if (top <= 0) return 0
  if (bottom >= 0) return 1
  return top / (top - bottom)
}

export function ForecastChart({ forecast, scenario }: { forecast: CashForecast; scenario: CashForecast | null }) {
  const [showTable, setShowTable] = useState(false)
  const id = useId().replace(/:/g, '')
  const maxNet = Math.max(1, ...forecast.forecast_days.map((d) => Math.abs(d.net_paise)))
  const rows: Row[] = forecast.forecast_days.map((d, i) => ({
    date: d.date,
    label: shortDate(d.date),
    balance: d.balance_paise,
    scenario: scenario?.forecast_days[i]?.balance_paise,
    inflows: d.inflows_paise,
    outflows: d.outflows_paise,
    net: d.net_paise,
    significant: d.net_paise !== 0 && Math.abs(d.net_paise) >= maxNet * SIGNIFICANT_SHARE,
  }))
  const balances = rows.map((r) => r.balance)
  const max = Math.max(...balances)
  const min = Math.min(...balances)
  // The filled area runs from the line to zero, so its box always includes zero.
  const fillOffset = zeroOffset(Math.max(max, 0), Math.min(min, 0))
  const strokeOffset = zeroOffset(max, min)
  const lowest = forecast.summary
  const lowestLabel = shortDate(lowest.minimum_balance_date)

  return (
    <section className="card chart-card" aria-labelledby={`${id}-title`}>
      <div className="chart-header">
        <div>
          <h2 id={`${id}-title`}>Projected balance, next 90 days</h2>
          <p className="muted small">Assumes every invoice is paid in full on its due date</p>
        </div>
      </div>
      <div className="chart-legend">
        <span>
          <span className="swatch swatch-forecast" aria-hidden="true" /> Forecast balance
        </span>
        {scenario?.scenario && (
          <span>
            <span className="swatch swatch-scenario" aria-hidden="true" /> Scenario: {scenario.scenario.invoice_ids.length}{' '}
            invoice{scenario.scenario.invoice_ids.length === 1 ? '' : 's'} paid {scenario.scenario.delay_days} days late
          </span>
        )}
        <button type="button" className="btn-link small chart-table-toggle" onClick={() => setShowTable((s) => !s)}>
          {showTable ? 'Show chart' : 'Show as table'}
        </button>
      </div>
      <div className="chart-area forecast-area">
        {showTable ? (
          <div className="table-wrap chart-table">
            <table className="table">
              <caption className="sr-only">Projected balance by day</caption>
              <thead>
                <tr>
                  <th>Date</th>
                  <th className="num">Balance</th>
                  {scenario && <th className="num">Scenario</th>}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.date}>
                    <td>{formatDate(r.date)}</td>
                    <td className="num">{formatINR(r.balance)}</td>
                    {scenario && <td className="num">{r.scenario === undefined ? '—' : formatINR(r.scenario)}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={rows} margin={{ top: 12, right: 12, left: 0, bottom: 0 }}>
              <defs>
                <linearGradient id={`${id}-fill`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset={0} style={{ stopColor: 'var(--forecast-pos)', stopOpacity: 0.28 }} />
                  <stop offset={fillOffset} style={{ stopColor: 'var(--forecast-pos)', stopOpacity: 0.08 }} />
                  <stop offset={fillOffset} style={{ stopColor: 'var(--forecast-neg)', stopOpacity: 0.08 }} />
                  <stop offset={1} style={{ stopColor: 'var(--forecast-neg)', stopOpacity: 0.28 }} />
                </linearGradient>
                <linearGradient id={`${id}-stroke`} x1="0" y1="0" x2="0" y2="1">
                  <stop offset={strokeOffset} style={{ stopColor: 'var(--forecast-pos)' }} />
                  <stop offset={strokeOffset} style={{ stopColor: 'var(--forecast-neg)' }} />
                </linearGradient>
              </defs>
              <CartesianGrid vertical={false} stroke="var(--chart-grid)" strokeWidth={1} />
              <XAxis
                dataKey="label"
                tickLine={false}
                axisLine={{ stroke: 'var(--chart-grid)' }}
                tick={{ fill: 'var(--chart-text)', fontSize: 12 }}
                interval="preserveStartEnd"
                minTickGap={28}
              />
              <YAxis
                tickFormatter={axisINR}
                tickLine={false}
                axisLine={false}
                tick={{ fill: 'var(--chart-text)', fontSize: 12 }}
                width={64}
                allowDecimals={false}
              />
              <ReferenceLine y={0} stroke="var(--chart-text)" strokeWidth={1} />
              <Tooltip
                content={ForecastTooltip}
                cursor={{ stroke: 'var(--chart-text)', strokeWidth: 1, strokeDasharray: '3 3' }}
                isAnimationActive={false}
              />
              <Area
                type="stepAfter"
                dataKey="balance"
                name="Forecast balance"
                baseValue={0}
                stroke={`url(#${id}-stroke)`}
                strokeWidth={2}
                fill={`url(#${id}-fill)`}
                isAnimationActive={false}
                activeDot={{ r: 5, strokeWidth: 2, stroke: 'var(--chart-surface)' }}
                dot={(props: { cx?: number; cy?: number; index?: number; payload?: Row }) => {
                  const { cx, cy, index, payload } = props
                  if (!payload?.significant || cx === undefined || cy === undefined) return <g key={`dot-${index}`} />
                  return (
                    <circle
                      key={`dot-${index}`}
                      cx={cx}
                      cy={cy}
                      r={4}
                      strokeWidth={2}
                      style={{
                        fill: 'var(--chart-surface)',
                        stroke: payload.balance < 0 ? 'var(--forecast-neg)' : 'var(--forecast-pos)',
                      }}
                    />
                  )
                }}
              />
              {scenario && (
                <Line
                  type="stepAfter"
                  dataKey="scenario"
                  name="Scenario"
                  stroke="var(--forecast-scenario)"
                  strokeWidth={2}
                  strokeDasharray="6 4"
                  dot={false}
                  isAnimationActive={false}
                />
              )}
              <ReferenceDot
                x={lowestLabel}
                y={lowest.minimum_balance_paise}
                r={7}
                fill="none"
                stroke={lowest.minimum_balance_paise < 0 ? 'var(--forecast-neg)' : 'var(--chart-text)'}
                strokeWidth={2}
                label={{ value: 'Lowest', position: 'bottom', fill: 'var(--chart-text)', fontSize: 11 }}
              />
            </ComposedChart>
          </ResponsiveContainer>
        )}
      </div>
    </section>
  )
}
