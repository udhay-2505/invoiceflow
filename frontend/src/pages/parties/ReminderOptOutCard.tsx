import { errorMessage } from '../../api/client'
import { useReminderOptOut } from '../../hooks/useParties'
import type { Party } from '../../types/api'

/** Automated payment reminders for this party: on, or opted out (and since when). */
export function ReminderOptOutCard({ party }: { party: Party }) {
  const toggle = useReminderOptOut(party.id)
  const optedOut = party.reminder_opt_out
  return (
    <section className="card" aria-labelledby="party-reminders">
      <h2 id="party-reminders">Payment reminders</h2>
      <label className="switch-row">
        <input
          type="checkbox"
          role="switch"
          checked={!optedOut}
          disabled={toggle.isPending}
          onChange={(e) => toggle.mutate(!e.target.checked)}
        />
        <span>
          Automatic reminders are <strong>{optedOut ? 'off' : 'on'}</strong>
        </span>
      </label>
      <p className="muted small">
        {optedOut
          ? `Opted out${party.reminder_opt_out_at ? ` on ${new Date(party.reminder_opt_out_at).toLocaleDateString('en-IN', { dateStyle: 'medium' })}` : ''}. Turn reminders back on only if they've asked to receive them again.`
          : party.email
            ? 'Reminders go to this email when an invoice is due soon, due today and overdue (1, 3, 7, 14 and 30 days).'
            : 'Add an email address to this party to send reminders.'}
      </p>
      {toggle.error && <p className="form-error">{errorMessage(toggle.error)}</p>}
    </section>
  )
}
