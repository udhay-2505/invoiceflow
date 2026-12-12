/** Party detail → Financial Summary (Phase 17C), fetched after the page itself has loaded. */
import { Link } from 'react-router-dom'
import { Line, LineChart, ResponsiveContainer, Tooltip, type TooltipContentProps, type TooltipValueType } from 'recharts'
import { errorMessage } from '../../api/client'
import { usePartyFinancialProfile } from '../../hooks/useIntelligence'
import { formatDate } from '../../utils/dates'
import { formatINR } from '../../utils/money'
import { RiskFlagBadges } from '../reports/RiskFlagBadges'
import { PageSkeleton } from '../../components/ui/Skeleton'

function days(value: number | null): string {
  return value === null ? '—' : `${value.toLocaleString('en-IN', { maximumFractionDigits: 1 })} days`
}

function SparkTooltip({ active, payload }: TooltipContentProps<TooltipValueType, string | number>) {
  if (!active || !payload?.length) return null
  const row = payload[0].payload as { month_label: string; total_paise: number }
  return (
    <div className="chart-tooltip" role="status">
      {row.month_label}: <strong>{formatINR(row.total_paise)}</strong>
    </div>
  )
}

export function FinancialSummaryCard({ partyId }: { partyId: string }) {
  const { data, isPending, isError, error } = usePartyFinancialProfile(partyId)
  return (
    <section className="card card-wide" aria-labelledby="party-financial">
      <div className="section-header">
        <h2 id="party-financial">Financial summary</h2>
        <Link to={`/reports?tab=party&party_id=${partyId}`} className="small">
          View full statement →
        </Link>
      </div>
      {isPending ? (
        <PageSkeleton variant="lines" />
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : (
        <Summary profile={data} />
      )}
    </section>
  )
}

function Summary({ profile }: { profile: NonNullable<ReturnType<typeof usePartyFinancialProfile>['data']> }) {
  const c = profile.as_customer
  const v = profile.as_vendor
  const spark = c.monthly_invoiced
  const sparkTotal = spark.reduce((sum, m) => sum + m.total_paise, 0)
  return (
    <>
      {c.invoice_count === 0 && v.invoice_count === 0 ? (
        <p className="muted">No confirmed invoices with this party yet.</p>
      ) : (
        <>
          {c.invoice_count > 0 && (
            <>
              <div className="party-metrics">
                <div>
                  <div className="stat-label">Lifetime revenue</div>
                  <div className="party-metric-value">{formatINR(c.lifetime_revenue_paise)}</div>
                  <div className="muted small">
                    {c.invoice_count} invoice{c.invoice_count === 1 ? '' : 's'}
                  </div>
                </div>
                <div>
                  <div className="stat-label">Avg Days to Pay</div>
                  <div className="party-metric-value">{days(c.avg_days_to_pay)}</div>
                  <div className="muted small">
                    {c.overdue_incident_count > 0 ? `${c.overdue_incident_count} paid late` : 'Across paid invoices'}
                  </div>
                </div>
                <div>
                  <div className="stat-label">Outstanding</div>
                  <div className="party-metric-value">{formatINR(c.outstanding_paise)}</div>
                  <div className="muted small">{c.overdue_paise > 0 ? `${formatINR(c.overdue_paise)} overdue` : 'Nothing overdue'}</div>
                </div>
                <div>
                  <div className="stat-label">Last invoice</div>
                  <div className="party-metric-value">{c.last_invoice_date ? formatDate(c.last_invoice_date) : '—'}</div>
                  <div className="muted small">
                    {c.last_payment_date ? `Last paid ${formatDate(c.last_payment_date)}` : 'No payments yet'}
                  </div>
                </div>
                <div className="party-spark">
                  <div className="stat-label">Invoiced, last 6 months</div>
                  {sparkTotal === 0 ? (
                    <div className="muted small">Nothing invoiced</div>
                  ) : (
                    <div
                      className="party-spark-chart"
                      role="img"
                      aria-label={`Invoiced per month: ${spark.map((m) => `${m.month_label} ${formatINR(m.total_paise)}`).join(', ')}`}
                    >
                      <ResponsiveContainer width="100%" height="100%">
                        <LineChart data={spark} margin={{ top: 4, right: 4, left: 4, bottom: 4 }}>
                          <Tooltip content={SparkTooltip} cursor={false} isAnimationActive={false} />
                          <Line
                            type="monotone"
                            dataKey="total_paise"
                            stroke="var(--chart-in)"
                            strokeWidth={2}
                            dot={false}
                            activeDot={{ r: 4, strokeWidth: 2, stroke: 'var(--chart-surface)' }}
                            isAnimationActive={false}
                          />
                        </LineChart>
                      </ResponsiveContainer>
                    </div>
                  )}
                </div>
              </div>
              <RiskFlagBadges flags={c.risk_flags} />
            </>
          )}
          {v.invoice_count > 0 && (
            <p className="muted small party-vendor-line">
              As a supplier: {formatINR(v.lifetime_spend_paise)} across {v.invoice_count} bill
              {v.invoice_count === 1 ? '' : 's'}
              {v.avg_days_we_pay !== null && ` · you pay in ${days(v.avg_days_we_pay)} on average`}
              {v.outstanding_paise > 0 && ` · ${formatINR(v.outstanding_paise)} still to pay`}
            </p>
          )}
        </>
      )}
    </>
  )
}
