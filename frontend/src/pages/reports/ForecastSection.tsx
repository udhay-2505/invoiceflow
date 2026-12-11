import { useState } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { Modal } from '../../components/shared/Modal'
import { useMe } from '../../hooks/useAuth'
import { isOpeningBalanceRequired, useCashForecast, useCashScenario } from '../../hooks/useCashflow'
import type { CashForecast, ForecastDay, ForecastInvoiceItem, ForecastItem } from '../../types/reports'
import { formatDate } from '../../utils/dates'
import { formatINR } from '../../utils/money'
import { OpeningBalanceForm } from '../settings/CashFlowForms'
import { ForecastChart } from './ForecastChart'

const MAX_SCENARIO_INVOICES = 20

function itemText(item: ForecastItem): string {
  if (item.type === 'recurring') return item.label
  const who = item.party_name ? ` · ${item.party_name}` : ''
  return `${item.reference || '(no number)'}${who}${item.delayed ? ' (delayed)' : ''}`
}

function ItemList({ items, sign }: { items: ForecastItem[]; sign: '+' | '−' }) {
  return (
    <ul className="forecast-items">
      {items.map((item, i) => (
        <li key={i}>
          <span>
            {item.type === 'invoice' ? (
              <Link to={`/invoices/${item.invoice_id}`}>{itemText(item)}</Link>
            ) : (
              <>
                {itemText(item)} <span className="muted small">recurring</span>
              </>
            )}
          </span>
          <span className="num">
            {sign}
            {formatINR(item.amount_paise)}
          </span>
        </li>
      ))}
    </ul>
  )
}

function BreakdownRow({ day }: { day: ForecastDay }) {
  const [open, setOpen] = useState(false)
  const hasItems = day.inflow_items.length + day.outflow_items.length > 0
  return (
    <>
      <tr className={day.balance_paise < 0 ? 'forecast-negative' : undefined}>
        <td>
          {hasItems ? (
            <button type="button" className="btn-link" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
              <span aria-hidden="true">{open ? '▾' : '▸'}</span> {formatDate(day.date)}
            </button>
          ) : (
            formatDate(day.date)
          )}
        </td>
        <td className="num">{day.inflows_paise ? formatINR(day.inflows_paise) : '—'}</td>
        <td className="num">{day.outflows_paise ? formatINR(day.outflows_paise) : '—'}</td>
        <td className="num">{day.net_paise ? formatINR(day.net_paise) : '—'}</td>
        <td className="num">{formatINR(day.balance_paise)}</td>
      </tr>
      {open && (
        <tr className="forecast-detail">
          <td colSpan={5}>
            {day.inflow_items.length > 0 && <ItemList items={day.inflow_items} sign="+" />}
            {day.outflow_items.length > 0 && <ItemList items={day.outflow_items} sign="−" />}
          </td>
        </tr>
      )}
    </>
  )
}

function DailyBreakdown({ forecast }: { forecast: CashForecast }) {
  const [allDays, setAllDays] = useState(false)
  const days = allDays ? forecast.forecast_days : forecast.forecast_days.filter((d) => d.net_paise !== 0 || d.inflow_items.length || d.outflow_items.length)
  return (
    <details className="card forecast-breakdown">
      <summary>
        <h2>Daily breakdown</h2>
      </summary>
      <label className="checkbox-inline small">
        <input type="checkbox" checked={allDays} onChange={(e) => setAllDays(e.target.checked)} /> Show all 90 days
      </label>
      {days.length === 0 ? (
        <p className="empty-state">No projected cash movements in the next 90 days</p>
      ) : (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Date</th>
                <th className="num">Inflows</th>
                <th className="num">Outflows</th>
                <th className="num">Net</th>
                <th className="num">Balance</th>
              </tr>
            </thead>
            <tbody>
              {days.map((d) => (
                <BreakdownRow key={d.date} day={d} />
              ))}
            </tbody>
          </table>
        </div>
      )}
    </details>
  )
}

/** "What if these invoices are paid N days late?": re-runs the forecast server-side. */
function ScenarioPanel({
  forecast,
  running,
  error,
  active,
  onRun,
  onClear,
}: {
  forecast: CashForecast
  running: boolean
  error: string | null
  active: boolean
  onRun: (delayDays: number, invoiceIds: string[]) => void
  onClear: () => void
}) {
  const [selected, setSelected] = useState<string[]>([])
  const [delay, setDelay] = useState(14)
  const candidates = new Map<string, ForecastInvoiceItem>()
  for (const day of forecast.forecast_days) {
    for (const item of day.inflow_items) {
      if (item.type === 'invoice' && !candidates.has(item.invoice_id)) candidates.set(item.invoice_id, item)
    }
  }
  const options = [...candidates.values()]
  const toggle = (id: string) =>
    setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : s.length < MAX_SCENARIO_INVOICES ? [...s, id] : s))

  return (
    <section className="card" aria-labelledby="scenario-title">
      <h2 id="scenario-title">What-if scenario</h2>
      {options.length === 0 ? (
        <p className="muted small">No unpaid sales invoices are due in the next 90 days.</p>
      ) : (
        <>
          <p className="muted small">Pick invoices you expect to be paid late and see how your balance changes.</p>
          <fieldset className="scenario-invoices">
            <legend className="sr-only">Invoices to delay (up to {MAX_SCENARIO_INVOICES})</legend>
            {options.map((o) => (
              <label key={o.invoice_id} className="checkbox-inline">
                <input type="checkbox" checked={selected.includes(o.invoice_id)} onChange={() => toggle(o.invoice_id)} />
                <span>
                  {o.reference || '(no number)'} · {o.party_name || '—'} · {formatINR(o.amount_paise)}{' '}
                  <span className="muted small">due {formatDate(o.due_date)}</span>
                </span>
              </label>
            ))}
          </fieldset>
          <div className="scenario-controls">
            <label>
              <span>
                Paid late by <strong>{delay}</strong> day{delay === 1 ? '' : 's'}
              </span>
              <input type="range" min={1} max={90} value={delay} onChange={(e) => setDelay(Number(e.target.value))} />
            </label>
            <input
              type="number"
              min={1}
              max={90}
              value={delay}
              aria-label="Days late"
              onChange={(e) => setDelay(Math.min(90, Math.max(1, Number(e.target.value) || 1)))}
            />
            <button
              type="button"
              className="btn-primary"
              disabled={running || selected.length === 0}
              onClick={() => onRun(delay, selected)}
            >
              {running ? 'Running…' : 'Run Scenario'}
            </button>
            {active && (
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  setSelected([])
                  onClear()
                }}
              >
                Clear Scenario
              </button>
            )}
          </div>
          {selected.length >= MAX_SCENARIO_INVOICES && (
            <p className="muted small">Up to {MAX_SCENARIO_INVOICES} invoices per scenario.</p>
          )}
        </>
      )}
      {error && <p className="form-error">{error}</p>}
    </section>
  )
}

function SummaryTiles({ forecast, scenario }: { forecast: CashForecast; scenario: CashForecast | null }) {
  const s = forecast.summary
  const sc = scenario?.summary
  return (
    <div className="stat-row forecast-tiles">
      <div className="stat-card">
        <div className="stat-label">Projected Inflows</div>
        <div className="stat-value">{formatINR(s.total_projected_inflows_paise)}</div>
        <div className="stat-hint">Invoices due + recurring income</div>
      </div>
      <div className="stat-card">
        <div className="stat-label">Projected Outflows</div>
        <div className="stat-value">{formatINR(s.total_projected_outflows_paise)}</div>
        <div className="stat-hint">Bills due + recurring costs</div>
      </div>
      <div className={`stat-card${s.minimum_balance_paise < 0 ? ' stat-card-bad' : ''}`}>
        <div className="stat-label">Minimum Balance</div>
        <div className="stat-value">{formatINR(s.minimum_balance_paise)}</div>
        <div className="stat-hint">
          {s.cash_positive_throughout ? 'Stays at or above zero' : '⚠ Goes below zero'}
          {sc && ` · scenario ${formatINR(sc.minimum_balance_paise)}`}
        </div>
      </div>
      <div className="stat-card">
        <div className="stat-label">Min Balance Date</div>
        <div className="stat-value">{formatDate(s.minimum_balance_date)}</div>
        <div className="stat-hint">{sc ? `Scenario: ${formatDate(sc.minimum_balance_date)}` : 'Lowest point in the window'}</div>
      </div>
    </div>
  )
}

/** Section 2 of the Cash Flow tab: the 90-day forecast (Phase 17B). */
export function ForecastSection() {
  const { data: me } = useMe()
  const forecast = useCashForecast()
  const scenario = useCashScenario()
  const [settingBalance, setSettingBalance] = useState(false)
  const canEdit = me?.role !== 'member'

  const balanceModal = settingBalance && (
    <Modal title="Set opening cash balance" onClose={() => setSettingBalance(false)}>
      <OpeningBalanceForm onDone={() => setSettingBalance(false)} />
    </Modal>
  )

  if (forecast.isPending) return <p className="muted">Loading forecast…</p>
  if (forecast.isError) {
    if (!isOpeningBalanceRequired(forecast.error)) return <p className="form-error">{errorMessage(forecast.error)}</p>
    return (
      <section className="card forecast-prompt">
        <h2>Set your opening cash balance to enable forecasting</h2>
        <p className="muted">
          The 90-day forecast starts from your bank balance, then adds invoices you'll collect and subtracts bills and
          recurring costs you'll pay.
        </p>
        {canEdit ? (
          <button type="button" className="btn-primary" onClick={() => setSettingBalance(true)}>
            Set Balance
          </button>
        ) : (
          <p className="muted small">Ask an owner or admin to set it.</p>
        )}
        {balanceModal}
      </section>
    )
  }

  const data = forecast.data
  const active = scenario.data ?? null
  return (
    <div className="report-body">
      <p className="muted small">
        Balance today <strong>{formatINR(data.current_balance_paise)}</strong>: {formatINR(data.opening_balance_paise)}{' '}
        opening balance on {formatDate(data.opening_balance_date)}
        {data.received_since_opening_paise > 0 && `, +${formatINR(data.received_since_opening_paise)} received since`}
        {data.paid_since_opening_paise > 0 && `, −${formatINR(data.paid_since_opening_paise)} paid since`}.{' '}
        {canEdit && (
          <>
            <button type="button" className="btn-link small" onClick={() => setSettingBalance(true)}>
              Update balance
            </button>{' '}
            ·{' '}
          </>
        )}
        <Link to="/settings/cash-flow" className="small">
          Recurring items
        </Link>
      </p>
      {balanceModal}
      <SummaryTiles forecast={data} scenario={active} />
      <ForecastChart forecast={data} scenario={active} />
      <ScenarioPanel
        forecast={data}
        running={scenario.isPending}
        error={scenario.isError ? errorMessage(scenario.error) : null}
        active={!!active}
        onRun={(delayDays, invoiceIds) => scenario.mutate({ delayDays, invoiceIds })}
        onClear={() => scenario.reset()}
      />
      <DailyBreakdown forecast={data} />
    </div>
  )
}
