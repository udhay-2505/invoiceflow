import { useState } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import {
  useDeleteRecurringItem,
  useOpeningBalance,
  useRecurringItems,
  useToggleRecurringItem,
} from '../../hooks/useCashflow'
import type { RecurringCashItem } from '../../types/reports'
import { formatDate } from '../../utils/dates'
import { formatINR } from '../../utils/money'
import { OpeningBalanceForm, RecurringItemForm } from './CashFlowForms'
import { FREQUENCY_LABELS } from './cashFlowLabels'
import { SettingsTabs } from './SettingsTabs'

function ordinal(n: number): string {
  const suffix = n % 10 === 1 && n !== 11 ? 'st' : n % 10 === 2 && n !== 12 ? 'nd' : n % 10 === 3 && n !== 13 ? 'rd' : 'th'
  return `${n}${suffix}`
}

function schedule(item: RecurringCashItem): string {
  if (item.frequency === 'weekly') {
    return item.day_of_month ? `Weekly, from the ${ordinal(item.day_of_month)}` : 'Weekly'
  }
  return `${FREQUENCY_LABELS[item.frequency]} · ${ordinal(item.day_of_month ?? 1)}`
}

/** /settings/cash-flow: the inputs of the 90-day forecast (Phase 17B). */
export default function CashFlowSettingsPage() {
  const balance = useOpeningBalance()
  const items = useRecurringItems()
  const toggle = useToggleRecurringItem()
  const remove = useDeleteRecurringItem()
  const [editing, setEditing] = useState<RecurringCashItem | 'new' | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)

  const run = async (work: () => Promise<unknown>) => {
    setActionError(null)
    try {
      await work()
    } catch (err) {
      setActionError(errorMessage(err))
    }
  }

  return (
    <>
      <SettingsTabs />
      <div className="page-header">
        <div>
          <h1>Cash flow</h1>
          <p className="muted">
            Your opening cash balance and known recurring costs feed the{' '}
            <Link to="/reports?tab=cash-flow">90-day cash flow forecast</Link>.
          </p>
        </div>
      </div>

      <section className="card settings-card" aria-labelledby="balance-title">
        <h2 id="balance-title">Opening cash balance</h2>
        {balance.isPending ? (
          <p className="muted">Loading…</p>
        ) : balance.isError ? (
          <p className="form-error">{errorMessage(balance.error)}</p>
        ) : (
          <>
            <p className="muted small">
              {balance.data.updated_at
                ? `Currently ${formatINR(balance.data.balance_paise)} as of ${formatDate(balance.data.updated_at)}.`
                : 'Not set yet: the forecast needs it to start from.'}
            </p>
            <OpeningBalanceForm key={balance.data.updated_at ?? 'unset'} current={balance.data} />
          </>
        )}
      </section>

      <section className="card settings-card" aria-labelledby="recurring-title">
        <div className="section-header">
          <h2 id="recurring-title">Recurring items</h2>
          {editing === null && (
            <button type="button" className="btn-primary" onClick={() => setEditing('new')}>
              Add Recurring Item
            </button>
          )}
        </div>
        <p className="muted small">Rent, salaries, subscriptions: cash that moves without an invoice.</p>
        {editing === 'new' && <RecurringItemForm item={null} onDone={() => setEditing(null)} />}
        {actionError && (
          <p className="form-error" role="alert">
            {actionError}
          </p>
        )}
        {items.isPending ? (
          <p className="muted">Loading…</p>
        ) : items.isError ? (
          <p className="form-error">{errorMessage(items.error)}</p>
        ) : items.data.length === 0 ? (
          <p className="empty-state">No recurring items yet</p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Label</th>
                  <th scope="col">Direction</th>
                  <th scope="col">Schedule</th>
                  <th scope="col" className="num">
                    Amount
                  </th>
                  <th scope="col">Active</th>
                  <th scope="col">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {items.data.map((item) =>
                  editing !== 'new' && editing?.id === item.id ? (
                    <tr key={item.id}>
                      <td colSpan={6}>
                        <RecurringItemForm item={item} onDone={() => setEditing(null)} />
                      </td>
                    </tr>
                  ) : (
                    <tr key={item.id} className={item.is_active ? undefined : 'row-inactive'}>
                      <td>{item.label}</td>
                      <td>{item.direction === 'in' ? 'Money in' : 'Money out'}</td>
                      <td>{schedule(item)}</td>
                      <td className="num">{formatINR(item.amount_paise)}</td>
                      <td>{item.is_active ? 'Yes' : <span className="muted">Paused</span>}</td>
                      <td>
                        <div className="action-links">
                          <button type="button" className="btn-link" onClick={() => setEditing(item)}>
                            Edit
                          </button>
                          <button
                            type="button"
                            className="btn-link"
                            onClick={() => run(() => toggle.mutateAsync({ id: item.id, isActive: !item.is_active }))}
                          >
                            {item.is_active ? 'Pause' : 'Resume'}
                          </button>
                          <button
                            type="button"
                            className="btn-link danger"
                            onClick={() => {
                              if (window.confirm(`Delete "${item.label}"?`)) run(() => remove.mutateAsync(item.id))
                            }}
                          >
                            Delete
                          </button>
                        </div>
                      </td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  )
}
