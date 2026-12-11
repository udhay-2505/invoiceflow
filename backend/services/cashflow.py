"""90-day cash flow forecast (Phase 17B).

    balance today = opening balance
                    + payments received since the opening balance's date (sent invoices)
                    - payments made since then (received invoices / supplier bills)

Then, for each of the next 90 days (tomorrow first):
    + what's still owed on sent invoices due that day       (projected inflow)
    - what's still owed on received invoices due that day   (projected outflow)
    ± active recurring items falling on that day             (rent, salaries, …)

Assumptions (conservative, as in CLAUDE_REFERENCE.md): every invoice is paid in full on
its due date. Invoices already overdue, due today, or without a due date aren't
projected: there's no date to put them on. The invoice scope is the reports' scope
(services/analytics.report_invoices): confirmed, non-archived INR invoices. Money is
integer paise throughout.
"""

from __future__ import annotations

import calendar
from collections import defaultdict
from datetime import date, timedelta
from uuid import UUID

from apps.invoices.services import annotate_status, workspace_today
from apps.workspaces.models import RecurringCashItem, Workspace
from services.analytics import (
    RECEIVED,
    SENT,
    report_invoices,
    report_payments,
    resolve_workspace,
    sum_paise,
)

FORECAST_DAYS = 90
MAX_SCENARIO_DELAY_DAYS = 90
MAX_SCENARIO_INVOICES = 20
QUARTER_MONTHS = (1, 4, 7, 10)  # Indian GST quarters start in Apr, Jul, Oct, Jan


class OpeningBalanceRequired(Exception):
    """The workspace hasn't set an opening cash balance, so there's nothing to start from."""


# --- recurring item dates ----------------------------------------------------------------


def _on_day(year: int, month: int, day: int) -> date:
    """`day` of the month, or the month's last day when the month is shorter."""
    return date(year, month, min(day, calendar.monthrange(year, month)[1]))


def _months(start: date, end: date):
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        yield year, month
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def occurrences(item: RecurringCashItem, start: date, end: date) -> list[date]:
    """Every date in [start, end] on which `item` falls.

    weekly:    every 7 days from the first date >= start on the item's day of the month
               (from `start` itself when day_of_month is None)
    monthly:   day_of_month of every month (last day of shorter months)
    quarterly: day_of_month of Jan / Apr / Jul / Oct
    """
    day = item.day_of_month
    if item.frequency == RecurringCashItem.Frequency.WEEKLY:
        if day is None:
            first = start
        else:
            first = next(
                d
                for y, m in _months(start, start + timedelta(days=62))
                if (d := _on_day(y, m, day)) >= start
            )
        dates = []
        current = first
        while current <= end:
            dates.append(current)
            current += timedelta(days=7)
        return dates

    months = list(_months(start, end))
    if item.frequency == RecurringCashItem.Frequency.QUARTERLY:
        months = [(y, m) for y, m in months if m in QUARTER_MONTHS]
    candidates = (_on_day(y, m, day or 1) for y, m in months)
    return [d for d in candidates if start <= d <= end]


# --- forecast ---------------------------------------------------------------------------------


def _current_balance(workspace: Workspace, today: date) -> tuple[int, int, int]:
    """(current balance, received since opening date, paid since opening date)."""
    since = workspace.opening_cash_balance_updated_at
    moved = report_payments(workspace).filter(payment_date__gt=since, payment_date__lte=today)
    totals = moved.aggregate(
        cash_in=sum_paise("amount_paise", invoice__direction=SENT),
        cash_out=sum_paise("amount_paise", invoice__direction=RECEIVED),
    )
    cash_in, cash_out = int(totals["cash_in"]), int(totals["cash_out"])
    return workspace.opening_cash_balance_paise + cash_in - cash_out, cash_in, cash_out


def _forecast(workspace: Workspace, delay_days: int = 0, delayed_ids: frozenset = frozenset()):
    if workspace.opening_cash_balance_updated_at is None:
        raise OpeningBalanceRequired()
    today = workspace_today(workspace)
    start, end = today + timedelta(days=1), today + timedelta(days=FORECAST_DAYS)
    current, received_since, paid_since = _current_balance(workspace, today)

    inflows: dict[date, list] = defaultdict(list)
    outflows: dict[date, list] = defaultdict(list)

    # Unpaid / part-paid invoices: what's still owed, on the (possibly delayed) due date.
    # A delayed invoice may come from up to delay_days before the window.
    earliest_due = start - timedelta(days=delay_days if delayed_ids else 0)
    invoices = (
        annotate_status(report_invoices(workspace), workspace)
        .filter(
            payment_status__in=["unpaid", "partially_paid"],
            due_date__gte=earliest_due,
            due_date__lte=end,
        )
        .order_by("due_date", "invoice_number", "id")
        .values(
            "id",
            "invoice_number",
            "direction",
            "due_date",
            "party__display_name",
            "outstanding_paise",
        )
    )
    for inv in invoices:
        delayed = inv["id"] in delayed_ids
        day = inv["due_date"] + timedelta(days=delay_days) if delayed else inv["due_date"]
        if not start <= day <= end:
            continue
        entry = {
            "type": "invoice",
            "invoice_id": str(inv["id"]),
            "reference": inv["invoice_number"] or "",
            "party_name": inv["party__display_name"] or "",
            "amount_paise": int(inv["outstanding_paise"]),
            "due_date": inv["due_date"].isoformat(),
            "delayed": delayed,
        }
        (inflows if inv["direction"] == SENT else outflows)[day].append(entry)

    for item in RecurringCashItem.objects.filter(workspace=workspace, is_active=True):
        entry = {
            "type": "recurring",
            "recurring_item_id": str(item.id),
            "label": item.label,
            "amount_paise": item.amount_paise,
        }
        target = inflows if item.direction == RecurringCashItem.Direction.IN else outflows
        for day in occurrences(item, start, end):
            target[day].append(entry)

    balance = current
    days = []
    for offset in range(FORECAST_DAYS):
        day = start + timedelta(days=offset)
        day_in = sum(e["amount_paise"] for e in inflows[day])
        day_out = sum(e["amount_paise"] for e in outflows[day])
        balance += day_in - day_out
        days.append(
            {
                "date": day.isoformat(),
                "inflows_paise": day_in,
                "outflows_paise": day_out,
                "net_paise": day_in - day_out,
                "balance_paise": balance,
                "inflow_items": inflows[day],
                "outflow_items": outflows[day],
            }
        )

    lowest = min(days, key=lambda d: d["balance_paise"])  # earliest day wins a tie
    return {
        "as_of": today.isoformat(),
        "opening_balance_paise": workspace.opening_cash_balance_paise,
        "opening_balance_date": workspace.opening_cash_balance_updated_at.isoformat(),
        "received_since_opening_paise": received_since,
        "paid_since_opening_paise": paid_since,
        "current_balance_paise": current,
        "forecast_days": days,
        "summary": {
            "total_projected_inflows_paise": sum(d["inflows_paise"] for d in days),
            "total_projected_outflows_paise": sum(d["outflows_paise"] for d in days),
            "minimum_balance_paise": lowest["balance_paise"],
            "minimum_balance_date": lowest["date"],
            # Never below zero on any day (a zero balance still counts as positive).
            "cash_positive_throughout": lowest["balance_paise"] >= 0,
        },
        "scenario": None,
    }


def forecast_90_days(workspace_id) -> dict:
    """The forecast from tomorrow for 90 days. Raises OpeningBalanceRequired when the
    workspace has no opening balance yet."""
    return _forecast(resolve_workspace(workspace_id))


def forecast_scenario(workspace_id, delay_days: int, invoice_ids: list) -> dict:
    """forecast_90_days with the given invoices' due dates moved `delay_days` later
    ("what if this client pays two weeks late?"). Same shape, plus `scenario`."""
    if not 0 <= delay_days <= MAX_SCENARIO_DELAY_DAYS:
        raise ValueError(f"delay_days must be between 0 and {MAX_SCENARIO_DELAY_DAYS}.")
    ids = frozenset(UUID(str(pk)) for pk in invoice_ids)
    result = _forecast(resolve_workspace(workspace_id), delay_days, ids)
    result["scenario"] = {
        "delay_days": delay_days,
        "invoice_ids": sorted(str(pk) for pk in ids),
    }
    return result
