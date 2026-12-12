/** Reports → Clients (Phase 17C): customers ranked five ways. Always the whole workspace. */
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { useClientRankings } from '../../hooks/useIntelligence'
import { formatDate } from '../../utils/dates'
import { formatINR } from '../../utils/money'
import { RiskFlagBadges } from './RiskFlagBadges'
import { PageSkeleton } from '../../components/ui/Skeleton'

function days(value: number | null): string {
  return value === null ? '—' : `${value.toLocaleString('en-IN', { maximumFractionDigits: 1 })} days`
}

function PartyLink({ id, name }: { id: string; name: string }) {
  return <Link to={`/parties/${id}`}>{name}</Link>
}

function Section({
  title,
  hint,
  count,
  empty,
  children,
}: {
  title: string
  hint: string
  count: number
  empty: string
  children: ReactNode
}) {
  return (
    <details className="card ranking-card" open>
      <summary>
        <h2>
          {title} <span className="muted small">({count})</span>
        </h2>
      </summary>
      <p className="muted small">{hint}</p>
      {count === 0 ? <p className="empty-state">{empty}</p> : <div className="table-wrap">{children}</div>}
    </details>
  )
}

export function ClientsTab() {
  const query = useClientRankings()
  if (query.isPending) return <PageSkeleton variant="table" />
  if (query.isError) return <p className="form-error">{errorMessage(query.error)}</p>
  const r = query.data
  return (
    <div className="report-body">
      <Section
        title="Top Clients by Revenue"
        hint="Lifetime sales invoices, top 10."
        count={r.by_revenue.length}
        empty="No sales invoices yet."
      >
        <table className="table">
          <thead>
            <tr>
              <th className="num">Rank</th>
              <th>Name</th>
              <th className="num">Lifetime revenue</th>
              <th className="num">Invoices</th>
              <th className="num">Avg Days to Pay</th>
            </tr>
          </thead>
          <tbody>
            {r.by_revenue.map((c, i) => (
              <tr key={c.party_id}>
                <td className="num">{i + 1}</td>
                <td>
                  <PartyLink id={c.party_id} name={c.party_name} />
                </td>
                <td className="num">{formatINR(c.lifetime_revenue_paise)}</td>
                <td className="num">{c.invoice_count}</td>
                <td className="num">{days(c.avg_days_to_pay)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>

      <Section
        title="Most Reliable Payers"
        hint="Fewest days from invoice date to full payment, across paid invoices. Top 10."
        count={r.most_reliable.length}
        empty="No fully paid invoices yet."
      >
        <table className="table">
          <thead>
            <tr>
              <th className="num">Rank</th>
              <th>Name</th>
              <th className="num">Avg Days to Pay</th>
              <th className="num">Paid invoices</th>
            </tr>
          </thead>
          <tbody>
            {r.most_reliable.map((c, i) => (
              <tr key={c.party_id}>
                <td className="num">{i + 1}</td>
                <td>
                  <PartyLink id={c.party_id} name={c.party_name} />
                  {c.fast_payer && <span className="fast-payer">⚡ Fast payer</span>}
                </td>
                <td className="num">{days(c.avg_days_to_pay)}</td>
                <td className="num">{c.paid_invoice_count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>

      <Section
        title="At-Risk Clients"
        hint="Customers with at least one risk flag, most overdue first."
        count={r.at_risk.length}
        empty="No customers are flagged."
      >
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Risk flags</th>
              <th className="num">Overdue</th>
              <th className="num">Outstanding</th>
            </tr>
          </thead>
          <tbody>
            {r.at_risk.map((c) => (
              <tr key={c.party_id}>
                <td>
                  <PartyLink id={c.party_id} name={c.party_name} />
                </td>
                <td>
                  <RiskFlagBadges flags={c.risk_flags} />
                </td>
                <td className="num">{formatINR(c.overdue_paise)}</td>
                <td className="num">{formatINR(c.outstanding_paise)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>

      <Section
        title="Churned Clients"
        hint="No invoice in the last 180 days."
        count={r.churned.length}
        empty="No churned customers."
      >
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>Last invoice</th>
              <th className="num">Lifetime revenue</th>
              <th>
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {r.churned.map((c) => (
              <tr key={c.party_id}>
                <td>
                  <PartyLink id={c.party_id} name={c.party_name} />
                </td>
                <td>{formatDate(c.last_invoice_date)}</td>
                <td className="num">{formatINR(c.lifetime_revenue_paise)}</td>
                <td className="num">
                  <Link className="btn-secondary btn-small" to={`/invoices/new?party_id=${c.party_id}`}>
                    Re-engage
                  </Link>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>

      <Section
        title="New This Month"
        hint="Customers whose first invoice is dated this month."
        count={r.new_this_month.length}
        empty="No new customers this month."
      >
        <table className="table">
          <thead>
            <tr>
              <th>Name</th>
              <th>First invoice date</th>
              <th className="num">Total</th>
            </tr>
          </thead>
          <tbody>
            {r.new_this_month.map((c) => (
              <tr key={c.party_id}>
                <td>
                  <PartyLink id={c.party_id} name={c.party_name} />
                </td>
                <td>{formatDate(c.first_invoice_date)}</td>
                <td className="num">{formatINR(c.total_paise)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Section>
    </div>
  )
}
