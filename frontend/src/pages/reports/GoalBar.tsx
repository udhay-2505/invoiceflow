import type { GoalProgress } from '../../types/reports'
import { GOAL_STATUS } from './goalLabels'

/** Progress bar: green when achieved, amber on track, red behind. */
export function GoalBar({ goal }: { goal: GoalProgress }) {
  const status = GOAL_STATUS[goal.status]
  const width = Math.min(100, Math.max(0, goal.progress_percent))
  return (
    <div
      className={`goal-bar goal-bar-${status.tone}`}
      role="progressbar"
      aria-label={goal.label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.round(width)}
      aria-valuetext={`${goal.progress_percent}% · ${status.label}`}
    >
      <span style={{ width: `${width}%` }} />
    </div>
  )
}
