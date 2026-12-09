import { useState } from 'react'
import { useForm } from 'react-hook-form'
import { errorMessage } from '../../api/client'
import { useUpdateSettings, useWorkspaceSettings } from '../../hooks/useSettings'
import { SettingsTabs } from './SettingsTabs'
import { applySettingsErrors } from './useSettingsForm'

// Kept as a raw string so the Windows path's backslashes stay literal.
const WINDOWS_TASK = String.raw`schtasks /Create /SC DAILY /ST 08:00 /TN "InvoiceFlow reminders" /TR "C:\path\to\invoiceflow\venv\Scripts\python.exe C:\path\to\invoiceflow\backend\manage.py send_reminders"`

function RemindersForm({ days }: { days: number }) {
  const save = useUpdateSettings()
  const [formError, setFormError] = useState<string | null>(null)
  const [saved, setSaved] = useState(false)
  const {
    register,
    handleSubmit,
    setError,
    formState: { errors, isSubmitting },
  } = useForm<{ reminder_window_days: string }>({ defaultValues: { reminder_window_days: String(days) } })

  const onSubmit = handleSubmit(async (values) => {
    setFormError(null)
    setSaved(false)
    try {
      await save.mutateAsync({ reminder_window_days: Number(values.reminder_window_days) })
      setSaved(true)
    } catch (error) {
      setFormError(applySettingsErrors(error, setError, ['reminder_window_days']))
    }
  })

  return (
    <form className="form-card settings-form" onSubmit={onSubmit} noValidate>
      {formError && <p className="form-error">{formError}</p>}
      <label className="field reminder-field">
        <span>Reminder window (days)</span>
        <input
          type="number"
          min={1}
          max={30}
          aria-invalid={!!errors.reminder_window_days}
          aria-describedby="reminder-help"
          {...register('reminder_window_days', {
            validate: (v) => {
              const n = Number(v)
              return (Number.isInteger(n) && n >= 1 && n <= 30) || 'Enter 1–30 days.'
            },
          })}
        />
        {errors.reminder_window_days && (
          <small className="field-error">{errors.reminder_window_days.message}</small>
        )}
        <small id="reminder-help" className="muted">
          Unpaid invoices due within this many days are flagged as <strong>Due soon</strong> on the dashboard
          and invoice list.
        </small>
      </label>
      <section className="schedule-box" aria-labelledby="schedule-heading">
        <h2 id="schedule-heading">Automatic payment reminders</h2>
        <p>
          Customers with an email address get a reminder when a receivable is <strong>due soon</strong> (within the
          window above), <strong>due today</strong> or <strong>overdue</strong>, at most once a day per invoice. Bills you
          owe (payables) are never reminded.
        </p>
        <p>
          Reminders are sent by a daily job on the server. Run it once a day, e.g. at 8:00 am:
        </p>
        <p className="schedule-label">Linux / macOS (cron):</p>
        <pre className="code-block">0 8 * * * cd /path/to/invoiceflow/backend &amp;&amp; ../venv/bin/python manage.py send_reminders</pre>
        <p className="schedule-label">Windows (Task Scheduler):</p>
        <pre className="code-block">{WINDOWS_TASK}</pre>
        <p className="muted small">
          Preview without sending: <code>python manage.py send_reminders --dry-run</code>. Running it twice on the
          same day sends nothing new.
        </p>
      </section>
      <div className="form-actions">
        {saved && (
          <span className="save-state" role="status">
            Saved
          </span>
        )}
        <button type="submit" className="btn-primary" disabled={isSubmitting}>
          {isSubmitting ? 'Saving…' : 'Save changes'}
        </button>
      </div>
    </form>
  )
}

/** /settings/reminders */
export default function RemindersPage() {
  const { data: settings, isPending, isError, error } = useWorkspaceSettings()
  return (
    <>
      <SettingsTabs />
      <div className="page-header">
        <div>
          <h1>Reminders</h1>
          <p className="muted">When invoices start showing as due soon.</p>
        </div>
      </div>
      {isPending ? (
        <p className="muted">Loading…</p>
      ) : isError ? (
        <p className="form-error">{errorMessage(error)}</p>
      ) : (
        <RemindersForm key={settings.id} days={settings.reminder_window_days} />
      )}
    </>
  )
}
