"""Dashboard aggregates. Everything is computed in the database and scoped to a workspace.

- "Today" and the due-soon cutoff come from the workspace timezone (utils/dates.py) and
  are passed to SQL as plain DATE values; CURRENT_DATE is never used.
- Status classification uses status_annotations() (utils/status.py) via annotate_status.
- Payment totals are pre-aggregated per invoice in a subquery (paid_total_subquery), so
  invoice rows are never multiplied by a payments join.
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Count, Q, Sum
from django.db.models.functions import Coalesce

from apps.invoices.models import Invoice
from apps.invoices.services import annotate_status, workspace_today
from apps.payments.models import Payment
from apps.workspaces.models import Workspace
from invoiceflow.utils.fields import paise_to_str

INCOMING = Invoice.Direction.INCOMING
OUTGOING = Invoice.Direction.OUTGOING
MONTH_ABBR = [calendar.month_abbr[m] for m in range(1, 13)]  # Jan..Dec
WEEKDAY_ABBR = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def active_invoices(workspace: Workspace):
    """Confirmed, non-archived invoices: what the dashboard reports on."""
    return Invoice.objects.filter(
        workspace=workspace,
        review_status=Invoice.ReviewStatus.CONFIRMED,
        is_archived=False,
    )


# --- summary -----------------------------------------------------------------------


def _sum(field: str, **conditions):
    return Coalesce(Sum(field, filter=Q(**conditions)), 0)


def _count(**conditions):
    return Count("id", filter=Q(**conditions))


def month_start_bounds(workspace: Workspace, today: date) -> tuple[datetime, datetime]:
    """[first instant of this month, first instant of next month) in the workspace tz."""
    tz = ZoneInfo(workspace.timezone)
    start = today.replace(day=1)
    nxt = (start + timedelta(days=32)).replace(day=1)
    return datetime.combine(start, time.min, tzinfo=tz), datetime.combine(nxt, time.min, tzinfo=tz)


def summary(workspace: Workspace) -> dict:
    qs = annotate_status(active_invoices(workspace), workspace)
    totals = qs.aggregate(
        rec_invoiced=_sum("total_paise", direction=INCOMING),
        rec_received=_sum("amount_paid_paise", direction=INCOMING),
        rec_outstanding=_sum("outstanding_paise", direction=INCOMING),
        pay_invoiced=_sum("total_paise", direction=OUTGOING),
        pay_paid=_sum("amount_paid_paise", direction=OUTGOING),
        pay_outstanding=_sum("outstanding_paise", direction=OUTGOING),
        overdue_in_count=_count(direction=INCOMING, timing_status="overdue"),
        overdue_in_amount=_sum("outstanding_paise", direction=INCOMING, timing_status="overdue"),
        overdue_out_count=_count(direction=OUTGOING, timing_status="overdue"),
        overdue_out_amount=_sum("outstanding_paise", direction=OUTGOING, timing_status="overdue"),
        due_soon_in=_count(direction=INCOMING, timing_status="due_soon"),
        due_soon_out=_count(direction=OUTGOING, timing_status="due_soon"),
    )
    month_from, month_to = month_start_bounds(workspace, workspace_today(workspace))
    this_month = active_invoices(workspace).filter(
        created_at__gte=month_from, created_at__lt=month_to
    )

    def money(key: str) -> str:
        return paise_to_str(int(totals[key]))

    return {
        "receivables": {
            "total_invoiced": money("rec_invoiced"),
            "total_received": money("rec_received"),
            # Sum of per-invoice outstanding (each floored at 0), so an overpayment on one
            # invoice never hides money still owed on another.
            "outstanding": money("rec_outstanding"),
        },
        "payables": {
            "total_invoiced": money("pay_invoiced"),
            "total_paid": money("pay_paid"),
            "outstanding": money("pay_outstanding"),
        },
        "overdue": {
            "incoming_count": totals["overdue_in_count"],
            "incoming_amount": money("overdue_in_amount"),
            "outgoing_count": totals["overdue_out_count"],
            "outgoing_amount": money("overdue_out_amount"),
        },
        "due_soon": {
            "incoming_count": totals["due_soon_in"],
            "outgoing_count": totals["due_soon_out"],
        },
        "invoices_this_month": this_month.count(),
    }


# --- chart -------------------------------------------------------------------------

VIEWS = ("weekly", "monthly", "yearly")


@dataclass(frozen=True)
class ChartRange:
    start: date
    end: date  # inclusive
    labels: list[str]
    period_label: str


def _shift_month(year: int, month: int, offset: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + offset
    return index // 12, index % 12 + 1


def _week_label(start: date, end: date) -> str:
    """'2–8 Dec 2026', '30 Nov – 6 Dec 2026' or '29 Dec 2026 – 4 Jan 2027'."""
    if start.year != end.year:
        return f"{start.day} {start:%b %Y} – {end.day} {end:%b %Y}"
    if start.month != end.month:
        return f"{start.day} {start:%b} – {end.day} {end:%b %Y}"
    return f"{start.day}–{end.day} {end:%b %Y}"


def chart_range(view: str, period: int, today: date) -> ChartRange:
    if view == "weekly":
        monday = today - timedelta(days=today.weekday()) + timedelta(weeks=period)
        sunday = monday + timedelta(days=6)
        return ChartRange(monday, sunday, list(WEEKDAY_ABBR), _week_label(monday, sunday))
    if view == "monthly":
        year, month = _shift_month(today.year, today.month, period)
        days = calendar.monthrange(year, month)[1]
        start = date(year, month, 1)
        return ChartRange(
            start,
            date(year, month, days),
            [str(d) for d in range(1, days + 1)],
            f"{start:%b %Y}",
        )
    if view == "yearly":
        year = today.year + period
        return ChartRange(date(year, 1, 1), date(year, 12, 31), list(MONTH_ABBR), str(year))
    raise ValueError(f"Unknown view: {view!r}")


def chart(workspace: Workspace, view: str, period: int) -> dict:
    """Money in (incoming invoices) and out (outgoing) per bucket, zero-filled.

    Source: payments.payment_date joined to invoices.direction (one invoice per payment,
    so the join can't multiply rows). Confirmed invoices only; payments on archived
    invoices still count, because that money really moved.
    """
    rng = chart_range(view, period, workspace_today(workspace))
    rows = (
        Payment.objects.filter(
            workspace=workspace,
            invoice__workspace=workspace,
            invoice__review_status=Invoice.ReviewStatus.CONFIRMED,
            payment_date__gte=rng.start,
            payment_date__lte=rng.end,
        )
        .values("payment_date", "invoice__direction")
        .annotate(total=Sum("amount_paise"))
        .order_by()
    )

    buckets = len(rng.labels)
    income = [0] * buckets
    expense = [0] * buckets
    for row in rows:
        day: date = row["payment_date"]
        if view == "weekly":
            index = (day - rng.start).days
        elif view == "monthly":
            index = day.day - 1
        else:
            index = day.month - 1
        target = income if row["invoice__direction"] == INCOMING else expense
        target[index] += int(row["total"])

    return {
        "view": view,
        "period": period,
        "period_label": rng.period_label,
        "start_date": rng.start.isoformat(),
        "end_date": rng.end.isoformat(),
        "labels": rng.labels,
        "income": [paise_to_str(v) for v in income],
        "expense": [paise_to_str(v) for v in expense],
    }
