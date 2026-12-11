/** Reports → Business Health (Phase 17C): score gauge, five dimensions, insights, history. */
import { useState } from 'react'
import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceArea,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
  type TooltipContentProps,
  type TooltipValueType,
} from 'recharts'
import { errorMessage } from '../../api/client'
import { useHealthScore } from '../../hooks/useIntelligence'
import type { HealthHistoryPoint, HealthScore, InsightLevel } from '../../types/reports'
import { formatDate } from '../../utils/dates'
import { DIMENSIONS, GRADE_BANDS, gradeOf, insightLevel, scoreColor } from './intelligenceLabels'

const GAUGE_RADIUS = 52
const GAUGE_CIRCUMFERENCE = 2 * Math.PI * GAUGE_RADIUS

function Gauge({ score }: { score: number }) {
  const grade = gradeOf(score)
  const band = GRADE_BANDS.find((b) => b.grade === grade)!
  return (
    <figure className="health-gauge" aria-label={`Health score ${score} out of 100, grade ${grade}`}>
      <svg viewBox="0 0 120 120" role="img" aria-hidden="true">
        <circle cx="60" cy="60" r={GAUGE_RADIUS} className="health-gauge-track" />
        <circle
          cx="60"
          cy="60"
          r={GAUGE_RADIUS}
          className="health-gauge-value"
          style={{
            stroke: scoreColor(score),
            strokeDasharray: `${(score / 100) * GAUGE_CIRCUMFERENCE} ${GAUGE_CIRCUMFERENCE}`,
          }}
          transform="rotate(-90 60 60)"
        />
        <text x="60" y="58" textAnchor="middle" className="health-gauge-grade">
          {grade}
        </text>
        <text x="60" y="80" textAnchor="middle" className="health-gauge-score">
          {score} / 100
        </text>
      </svg>
      <figcaption>
        <strong>{band.label}</strong>
        <span className="muted small">as of today</span>
      </figcaption>
    </figure>
  )
}

function DimensionBars({ health }: { health: HealthScore }) {
  return (
    <ul className="health-dimensions">
      {DIMENSIONS.map((d) => {
        const score = health[d.scoreKey]
        const data = health.score_data[d.key]
        return (
          <li key={d.key}>
            <div className="health-dimension-head">
              <span>
                {d.label} <span className="muted small">· {Math.round(health.weights[d.key] * 100)}%</span>
              </span>
              <strong>{score}</strong>
            </div>
            <div
              className="health-bar"
              role="meter"
              aria-label={d.label}
              aria-valuemin={0}
              aria-valuemax={100}
              aria-valuenow={score}
            >
              <span style={{ width: `${score}%`, background: scoreColor(score) }} />
            </div>
            <p className="muted small">{data.reason}</p>
          </li>
        )
      })}
    </ul>
  )
}

const INSIGHT_ICONS: Record<InsightLevel, { icon: string; label: string }> = {
  good: { icon: '✓', label: 'Good' },
  warning: { icon: '!', label: 'Warning' },
  critical: { icon: '✕', label: 'Critical' },
}

function Insights({ health }: { health: HealthScore }) {
  const items = health.insights.map((text, i) => ({
    text,
    level: insightLevel(text, health.insight_details?.[i]?.level),
  }))
  return (
    <section className="card" aria-labelledby="health-insights">
      <h2 id="health-insights">Insights</h2>
      <ul className="health-insights">
        {items.map((item) => (
          <li key={item.text} className={`health-insight health-insight-${item.level}`}>
            <span className="health-insight-icon" role="img" aria-label={INSIGHT_ICONS[item.level].label}>
              {INSIGHT_ICONS[item.level].icon}
            </span>
            <span>{item.text}</span>
          </li>
        ))}
      </ul>
    </section>
  )
}

const BAND_FILL: Record<string, string> = {
  A: 'var(--health-a)',
  B: 'var(--health-b)',
  C: 'var(--health-c)',
  D: 'var(--health-d)',
}

const SHORT = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short', timeZone: 'UTC' })
function shortDate(iso: string): string {
  const [y, m, d] = iso.split('-').map(Number)
  return SHORT.format(new Date(Date.UTC(y, m - 1, d)))
}

function HistoryTooltip({ active, payload }: TooltipContentProps<TooltipValueType, string | number>) {
  if (!active || !payload?.length) return null
  const row = payload[0].payload as HealthHistoryPoint
  return (
    <div className="chart-tooltip" role="status">
      <div className="chart-tooltip-title">Week of {formatDate(row.date)}</div>
      <div className="chart-tooltip-row">
        Score <strong>{row.overall_score}</strong> · grade {row.grade}
      </div>
    </div>
  )
}

function HistoryChart({ history }: { history: HealthHistoryPoint[] }) {
  const [showTable, setShowTable] = useState(false)
  const rows = history.map((h) => ({ ...h, label: shortDate(h.date) }))
  return (
    <section className="card chart-card" aria-labelledby="health-history">
      <div className="chart-header">
        <div>
          <h2 id="health-history">Overall score, last 12 weeks</h2>
          <p className="muted small">Saved weekly. Bands show the grade ranges.</p>
        </div>
      </div>
      {history.length === 0 ? (
        <p className="empty-state">
          No weekly scores saved yet. The first one is recorded by the weekly <code>compute_health_score</code> job.
        </p>
      ) : (
        <>
          <div className="chart-legend">
            {GRADE_BANDS.map((b) => (
              <span key={b.grade}>
                <span className={`swatch swatch-band swatch-health-${b.grade.toLowerCase()}`} aria-hidden="true" /> {b.grade}{' '}
                ({b.min}–{b.grade === 'A' ? 100 : b.max - 1})
              </span>
            ))}
            <button type="button" className="btn-link small chart-table-toggle" onClick={() => setShowTable((s) => !s)}>
              {showTable ? 'Show chart' : 'Show as table'}
            </button>
          </div>
          <div className="chart-area health-history-area">
            {showTable ? (
              <div className="table-wrap chart-table">
                <table className="table">
                  <caption className="sr-only">Weekly health score</caption>
                  <thead>
                    <tr>
                      <th>Week of</th>
                      <th className="num">Score</th>
                      <th>Grade</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.map((h) => (
                      <tr key={h.date}>
                        <td>{formatDate(h.date)}</td>
                        <td className="num">{h.overall_score}</td>
                        <td>{h.grade}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={rows} margin={{ top: 12, right: 16, left: 0, bottom: 0 }}>
                  {GRADE_BANDS.map((b) => (
                    <ReferenceArea
                      key={b.grade}
                      y1={b.min}
                      y2={b.max}
                      fill={BAND_FILL[b.grade]}
                      fillOpacity={0.1}
                      stroke="none"
                      ifOverflow="hidden"
                    />
                  ))}
                  <CartesianGrid vertical={false} stroke="var(--chart-grid)" strokeWidth={1} />
                  <XAxis
                    dataKey="label"
                    tickLine={false}
                    axisLine={{ stroke: 'var(--chart-grid)' }}
                    tick={{ fill: 'var(--chart-text)', fontSize: 12 }}
                    interval="preserveStartEnd"
                  />
                  <YAxis
                    domain={[0, 100]}
                    ticks={[0, 40, 60, 80, 100]}
                    tickLine={false}
                    axisLine={false}
                    tick={{ fill: 'var(--chart-text)', fontSize: 12 }}
                    width={36}
                  />
                  <Tooltip
                    content={HistoryTooltip}
                    cursor={{ stroke: 'var(--chart-text)', strokeWidth: 1, strokeDasharray: '3 3' }}
                    isAnimationActive={false}
                  />
                  <Line
                    type="monotone"
                    dataKey="overall_score"
                    name="Overall score"
                    stroke="var(--chart-text-strong)"
                    strokeWidth={2}
                    dot={{ r: 4, strokeWidth: 2, stroke: 'var(--chart-surface)', fill: 'var(--chart-text-strong)' }}
                    activeDot={{ r: 5, strokeWidth: 2, stroke: 'var(--chart-surface)' }}
                    isAnimationActive={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            )}
          </div>
        </>
      )}
    </section>
  )
}

export function HealthTab() {
  const query = useHealthScore()
  if (query.isPending) return <p className="muted">Calculating health score…</p>
  if (query.isError) return <p className="form-error">{errorMessage(query.error)}</p>
  const { current, history } = query.data
  return (
    <div className="report-body">
      <section className="card health-summary" aria-label="Business health score">
        <Gauge score={current.overall_score} />
        <DimensionBars health={current} />
      </section>
      <Insights health={current} />
      <HistoryChart history={history} />
    </div>
  )
}
