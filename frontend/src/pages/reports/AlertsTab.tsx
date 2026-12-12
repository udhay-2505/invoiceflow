/** Reports → Alerts (Phase 17D): every active alert, filterable, dismissable. */
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { errorMessage } from '../../api/client'
import { useDismissAlert, useDismissAllAlerts, useAlerts, useGenerateAlerts } from '../../hooks/useAlerts'
import { useMe } from '../../hooks/useAuth'
import type { AlertSeverity, BusinessAlert } from '../../types/reports'
import { alertLink, SEVERITY, timeAgo } from './goalLabels'
import { PageSkeleton } from '../../components/ui/Skeleton'
import { X } from 'lucide-react'

const FILTERS: { value: AlertSeverity | undefined; label: string }[] = [
  { value: undefined, label: 'All' },
  { value: 'critical', label: 'Critical' },
  { value: 'warning', label: 'Warning' },
  { value: 'info', label: 'Info' },
]

function AlertCard({ alert, now }: { alert: BusinessAlert; now: number }) {
  const dismiss = useDismissAlert()
  const link = alertLink(alert)
  const severity = SEVERITY[alert.severity]
  return (
    <li className={`alert-card alert-card-${alert.severity}`}>
      <span className="alert-card-icon" aria-hidden="true">
        {severity.icon}
      </span>
      <div className="alert-card-main">
        <div className="alert-card-head">
          <span className={`severity-badge severity-badge-${alert.severity}`}>{severity.label}</span>
          <span className="muted small">{timeAgo(alert.created_at, now)}</span>
        </div>
        <h3>{link ? <Link to={link}>{alert.title}</Link> : alert.title}</h3>
        <p>{alert.body}</p>
      </div>
      <button
        type="button"
        className="btn-link alert-card-dismiss"
        aria-label={`Dismiss: ${alert.title}`}
        disabled={dismiss.isPending}
        onClick={() => dismiss.mutate(alert.id)}
      >
        <X size={14} aria-hidden="true" />
      </button>
    </li>
  )
}

export function AlertsTab() {
  const [severity, setSeverity] = useState<AlertSeverity | undefined>()
  const query = useAlerts(severity)
  const dismissAll = useDismissAllAlerts()
  const generate = useGenerateAlerts()
  const canGenerate = useMe().data?.role !== 'member' // UI hint; the server enforces it
  const [now] = useState(() => Date.now())
  const alerts = query.data ?? []
  const has = (s: AlertSeverity) => alerts.some((a) => a.severity === s)
  const error = dismissAll.error ?? generate.error

  return (
    <div className="report-body">
      <div className="alerts-toolbar">
        <div className="segmented" role="group" aria-label="Severity">
          {FILTERS.map((f) => (
            <button key={f.label} type="button" aria-pressed={severity === f.value} onClick={() => setSeverity(f.value)}>
              {f.label}
            </button>
          ))}
        </div>
        <div className="alerts-actions">
          {(['warning', 'info'] as const).map((s) => (
            <button
              key={s}
              type="button"
              className="btn-secondary"
              disabled={dismissAll.isPending || !has(s)}
              onClick={() => dismissAll.mutate({ severity: s })}
            >
              Dismiss All {s === 'warning' ? 'Warnings' : 'Info'}
            </button>
          ))}
          {canGenerate && (
            <button type="button" className="btn-secondary" disabled={generate.isPending} onClick={() => generate.mutate()}>
              {generate.isPending ? 'Checking…' : 'Regenerate alerts'}
            </button>
          )}
        </div>
      </div>
      {generate.data && (
        <p className="muted small" role="status">
          {generate.data.created === 0
            ? 'No new alerts.'
            : `${generate.data.created} new alert${generate.data.created === 1 ? '' : 's'}.`}
          {generate.data.resolved > 0 && ` ${generate.data.resolved} resolved.`}
        </p>
      )}
      {error && <p className="form-error">{errorMessage(error)}</p>}

      {query.isPending ? (
        <PageSkeleton variant="table" />
      ) : query.isError ? (
        <p className="form-error">{errorMessage(query.error)}</p>
      ) : alerts.length === 0 ? (
        <p className="empty-state">
          {severity ? `No active ${severity} alerts.` : 'No active alerts. Your business looks healthy.'}
        </p>
      ) : (
        <ul className="alert-cards">
          {alerts.map((a) => (
            <AlertCard key={a.id} alert={a} now={now} />
          ))}
        </ul>
      )}
    </div>
  )
}
