import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis, type TooltipContentProps, type TooltipValueType } from 'recharts'
import { errorMessage } from '../../api/client'
import { AXIS_TICK, axisINR, CHART_COLORS, useMountAnimation } from '../../components/charts/chartKit'
import { Card, CardHeader } from '../../components/ui/Card'
import { useReport } from '../../hooks/useReports'
import type { TrendMonth } from '../../types/reports'
import { formatINR } from '../../utils/money'

interface Row {
  label: string
  revenue: number
}

function TrendTooltip({ active, payload, label }: TooltipContentProps<TooltipValueType, string | number>) {
  if (!active || !payload?.length) return null
  const row = payload[0].payload as Row
  return (
    <div className="chart-tooltip" role="status">
      <div className="chart-tooltip-title">{label}</div>
      <div className="chart-tooltip-row">
        <span className="swatch swatch-primary" aria-hidden="true" />
        Revenue <strong>{formatINR(row.revenue)}</strong>
      </div>
    </div>
  )
}

/** Sales invoiced per month, last 12 months (the Reports P&L trend). */
export function RevenueTrendChart() {
  const trend = useReport<TrendMonth[]>('revenue-trend', { months: 12 })
  const animation = useMountAnimation()
  const rows: Row[] = (trend.data ?? []).map((m) => ({ label: m.month_label, revenue: m.revenue_paise }))
  const total = rows.reduce((sum, r) => sum + r.revenue, 0)

  return (
    <Card className="dash-chart" aria-labelledby="revenue-trend-title">
      <CardHeader
        titleId="revenue-trend-title"
        title="Revenue trend"
        subtitle={trend.data ? `Sales invoices, last 12 months · ${formatINR(total)}` : 'Sales invoices, last 12 months'}
        flush
      />
      <div className="dash-chart-area">
        {trend.isPending ? (
          <div className="ui-skeleton dash-chart-skeleton" role="status" aria-label="Loading chart" />
        ) : trend.isError ? (
          <p className="form-error">{errorMessage(trend.error)}</p>
        ) : total === 0 ? (
          <div className="dash-chart-empty">No sales invoices in the last 12 months</div>
        ) : (
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={rows} barCategoryGap="28%" margin={{ top: 8, right: 4, left: 0, bottom: 0 }}>
              <CartesianGrid vertical={false} stroke={CHART_COLORS.grid} />
              <XAxis dataKey="label" tickLine={false} axisLine={{ stroke: CHART_COLORS.grid }} tick={AXIS_TICK} interval="preserveStartEnd" minTickGap={6} />
              <YAxis tickFormatter={axisINR} tickLine={false} axisLine={false} tick={AXIS_TICK} width={52} allowDecimals={false} />
              <Tooltip content={TrendTooltip} cursor={{ fill: 'var(--color-bg-hover)' }} isAnimationActive={false} />
              <Bar dataKey="revenue" name="Revenue" fill={CHART_COLORS.primary} radius={[4, 4, 0, 0]} maxBarSize={22} {...animation} />
            </BarChart>
          </ResponsiveContainer>
        )}
      </div>
    </Card>
  )
}
