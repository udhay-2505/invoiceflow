/** Reports → Goals (Phase 17D): financial targets with live progress. */
import { useState } from 'react'
import { errorMessage } from '../../api/client'
import { Modal } from '../../components/shared/Modal'
import { useMe } from '../../hooks/useAuth'
import { useDeleteGoal, useGoals } from '../../hooks/useGoals'
import type { FinancialGoal } from '../../types/reports'
import { formatDate } from '../../utils/dates'
import { formatINR } from '../../utils/money'
import { GoalBar } from './GoalBar'
import { GoalForm } from './GoalForm'
import { GOAL_STATUS, GOAL_TYPE_LABELS, goalProgressText } from './goalLabels'
import { PageSkeleton } from '../../components/ui/Skeleton'

function GoalCard({ goal, canEdit, onEdit }: { goal: FinancialGoal; canEdit: boolean; onEdit: () => void }) {
  const remove = useDeleteGoal()
  const status = GOAL_STATUS[goal.status]
  const overdue = goal.goal_type === 'overdue_reduction'
  return (
    <li className="card goal-card">
      <div className="goal-card-head">
        <div>
          <h3>{goal.label}</h3>
          <span className="badge">{GOAL_TYPE_LABELS[goal.goal_type]}</span>
        </div>
        <span className={`goal-status goal-status-${status.tone}`}>{status.label}</span>
      </div>
      <GoalBar goal={goal} />
      <div className="goal-card-meta">
        <span>
          {overdue
            ? `${formatINR(goal.current_value_paise)} overdue now · target below ${formatINR(goal.target_value_paise)}`
            : goalProgressText(goal.unit, goal.current_value_paise, goal.target_value_paise)}{' '}
          <span className="muted">({goal.progress_percent}%)</span>
        </span>
        <span className="muted small">
          {goal.status === 'not_started'
            ? `Starts ${formatDate(goal.start_date)}`
            : goal.days_remaining > 0
              ? `${goal.days_remaining} day${goal.days_remaining === 1 ? '' : 's'} left · ends ${formatDate(goal.end_date)}`
              : `Ended ${formatDate(goal.end_date)}`}
        </span>
      </div>
      {goal.goal_type === 'collection_rate' && !goal.has_data && (
        <p className="muted small">No invoices have fallen due in this period yet.</p>
      )}
      {canEdit && (
        <div className="goal-card-actions">
          <button type="button" className="btn-link" onClick={onEdit}>
            Edit
          </button>
          <button
            type="button"
            className="btn-link danger"
            disabled={remove.isPending}
            onClick={() => {
              if (window.confirm(`Delete the goal "${goal.label}"?`)) remove.mutate(goal.id)
            }}
          >
            Delete
          </button>
        </div>
      )}
      {remove.isError && <p className="form-error">{errorMessage(remove.error)}</p>}
    </li>
  )
}

export function GoalsTab() {
  const query = useGoals()
  const canEdit = useMe().data?.role !== 'member' // UI hint; the server enforces it
  const [editing, setEditing] = useState<FinancialGoal | 'new' | null>(null)

  return (
    <div className="report-body">
      <div className="section-header">
        <p className="muted small">Progress updates live from your invoices and payments.</p>
        {canEdit && (
          <button type="button" className="btn-primary" onClick={() => setEditing('new')}>
            Add goal
          </button>
        )}
      </div>
      {query.isPending ? (
        <PageSkeleton variant="table" />
      ) : query.isError ? (
        <p className="form-error">{errorMessage(query.error)}</p>
      ) : query.data.length === 0 ? (
        <p className="empty-state">No goals yet.{canEdit && ' Add one to track it on your dashboard.'}</p>
      ) : (
        <ul className="goal-cards">
          {query.data.map((g) => (
            <GoalCard key={g.id} goal={g} canEdit={canEdit} onEdit={() => setEditing(g)} />
          ))}
        </ul>
      )}
      {editing && (
        <Modal title={editing === 'new' ? 'Add goal' : 'Edit goal'} onClose={() => setEditing(null)}>
          <GoalForm goal={editing === 'new' ? undefined : editing} onDone={() => setEditing(null)} />
        </Modal>
      )}
    </div>
  )
}
