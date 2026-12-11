"""Financial goal progress (Phase 17D). Inputs come from services/analytics.py.

Units: FinancialGoal.target_value_paise is paise (revenue / overdue goals), basis points
(collection_rate: 95% = 9500) or count × 100 (new_clients); current / projected values
use the same unit as the target.

- Revenue goals: sent-invoice revenue dated from start_date to today (or end_date).
- collection_rate: % of the value of sent invoices due in the period paid on or before
  the due date (analytics.on_time_collection), in basis points.
- new_clients: parties whose first-ever sent invoice falls in the period.
- overdue_reduction: overdue receivables right now; achieved while below the target.

Projection: revenue and new-client goals extrapolate linearly to end_date from the days
elapsed so far (start_date and today included); a rate or an overdue balance is projected
as its current value. on_track = achieved, or projected to reach the target.
"""

from __future__ import annotations

from datetime import date

from apps.invoices.services import workspace_today
from apps.workspaces.models import FinancialGoal
from services.analytics import (
    SENT,
    new_customer_count,
    on_time_collection,
    overdue_receivables_paise,
    resolve_workspace,
    revenue_summary,
)

Goal = FinancialGoal.GoalType
REVENUE_GOALS = {Goal.MONTHLY_REVENUE, Goal.QUARTERLY_REVENUE, Goal.ANNUAL_REVENUE}
EXTRAPOLATED = REVENUE_GOALS | {Goal.NEW_CLIENTS}


def goal_unit(goal_type: str) -> str:
    if goal_type == Goal.COLLECTION_RATE:
        return "basis_points"
    if goal_type == Goal.NEW_CLIENTS:
        return "count"
    return "paise"


def _current(workspace, goal: FinancialGoal, until: date) -> tuple[int, bool]:
    """(current value in the goal's unit, whether there's anything to measure yet)."""
    if goal.goal_type in REVENUE_GOALS:
        return revenue_summary(workspace, goal.start_date, until)["total_paise"], True
    if goal.goal_type == Goal.NEW_CLIENTS:
        return new_customer_count(workspace, goal.start_date, until) * 100, True
    if goal.goal_type == Goal.COLLECTION_RATE:
        data = on_time_collection(workspace, SENT, goal.start_date, until)
        if not data["due_value_paise"]:
            return 0, False
        return round(data["on_time_paise"] * 10_000 / data["due_value_paise"]), True
    if goal.goal_type == Goal.OVERDUE_REDUCTION:
        return overdue_receivables_paise(workspace), True
    raise ValueError(f"Unknown goal type {goal.goal_type}")


def compute_goal_progress(workspace_id, goal: FinancialGoal, today: date | None = None) -> dict:
    workspace = resolve_workspace(workspace_id)
    today = today or workspace_today(workspace)
    target = goal.target_value_paise
    started = today >= goal.start_date
    until = min(today, goal.end_date)

    if started or goal.goal_type == Goal.OVERDUE_REDUCTION:
        current, has_data = _current(workspace, goal, until)
    else:
        current, has_data = 0, False

    if goal.goal_type == Goal.OVERDUE_REDUCTION:
        achieved = current < target
        progress = max(0.0, 100 * (1 - current / target))
        projected = current
    else:
        achieved = current >= target
        progress = current * 100 / target
        if goal.goal_type in EXTRAPOLATED and started and today < goal.end_date:
            elapsed = (today - goal.start_date).days + 1
            total = (goal.end_date - goal.start_date).days + 1
            projected = round(current * total / elapsed)
        else:
            projected = current

    on_track = achieved or (
        projected >= target if goal.goal_type != Goal.OVERDUE_REDUCTION else False
    )
    if not started and goal.goal_type != Goal.OVERDUE_REDUCTION:
        on_track = True  # nothing to judge yet
    if not has_data and started:
        on_track = True  # e.g. no invoice has fallen due yet: nothing to judge
    if achieved:
        status = "achieved"
    elif not started:
        status = "not_started"
    elif not has_data:
        status = "no_data"
    elif today > goal.end_date:
        status = "missed"
    else:
        status = "on_track" if on_track else "behind"

    return {
        "goal_id": str(goal.id),
        "goal_type": goal.goal_type,
        "label": goal.label,
        "period": goal.period,
        "start_date": goal.start_date.isoformat(),
        "end_date": goal.end_date.isoformat(),
        "unit": goal_unit(goal.goal_type),
        "target_value_paise": target,
        "current_value_paise": current,
        "progress_percent": round(progress, 1),
        "is_achieved": achieved,
        "days_remaining": max(0, (goal.end_date - today).days),
        "on_track": on_track,
        "projected_value_paise": projected,
        "has_data": has_data,
        "status": status,
    }


def compute_all_goals(workspace_id) -> list:
    """Progress for every active goal, newest first."""
    workspace = resolve_workspace(workspace_id)
    today = workspace_today(workspace)
    return [
        compute_goal_progress(workspace, goal, today)
        for goal in FinancialGoal.objects.filter(workspace=workspace, is_active=True)
    ]
