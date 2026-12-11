"""Business alerts (Phase 17D): generated from live data, stored as BusinessAlert rows.

`python manage.py generate_alerts` runs this daily for every workspace; owners/admins can
also run it on demand (POST /api/alerts/generate/), and the dashboard runs it at most once a
day per workspace when it loads (`generate_if_due`).

Idempotency: every alert has a `dedupe_key` naming one occurrence, unique per workspace.
- Invoice / estimate alerts: one per invoice (or estimate) per alert type. Large-invoice
  alerts are per invoice per due date.
- client_not_invoiced: one per party per "last invoice date", so invoicing the party and
  then going quiet again is a new occurrence.
- revenue_drop, concentration_risk: one per calendar month; gst_quarter_closing: one per
  GST quarter; cash_flow_warning: one per projected low-point date.
- concentration_risk is also skipped while an earlier one is still undismissed.
A key that already exists, dismissed or not, is skipped: dismissing closes that occurrence,
and the next occurrence (next period, a new shortfall date…) is raised again.

Stale alerts resolve themselves: when an alert's condition no longer holds (the invoice was
paid, the estimate converted, the party invoiced, the shortfall gone…), the engine marks it
dismissed with dismissed_by empty.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Case, IntegerField, Value, When
from django.utils import timezone

from apps.estimates.models import Estimate
from apps.invoices.services import annotate_status, workspace_today
from apps.workspaces.models import BusinessAlert, Workspace
from services import cashflow
from services.analytics import (
    SENT,
    gst_quarter,
    gst_summary,
    month_to_date_revenue,
    report_invoices,
    resolve_workspace,
    revenue_by_party,
)
from services.client_intelligence import customer_summaries
from utils.money import format_inr
from utils.status import estimate_status_annotation

logger = logging.getLogger(__name__)

OVERDUE_WARNING_DAYS = (7, 13)
OVERDUE_CRITICAL_DAYS = 30
LARGE_INVOICE_PAISE = 50_000_00  # ₹50,000
LARGE_DUE_WITHIN_DAYS = 3
REVENUE_DROP_PERCENT = 20
CLIENT_QUIET_DAYS = 60
CLIENT_QUIET_MAX = 5
ESTIMATE_WAIT_DAYS = 7
CONCENTRATION_PERCENT = 60
GST_CLOSING_DAYS = 7

ALERT_TYPES = (
    "invoice_overdue_7",
    "invoice_overdue_30",
    "large_invoice_due_soon",
    "revenue_drop",
    "client_not_invoiced",
    "estimate_not_converted",
    "concentration_risk",
    "cash_flow_warning",
    "gst_quarter_closing",
)
SEVERITY_RANK = {"critical": 0, "warning": 1, "info": 2}

Severity = BusinessAlert.Severity
Entity = BusinessAlert.EntityType


@dataclass
class Candidate:
    alert_type: str
    severity: str
    title: str
    body: str
    dedupe_key: str
    entity_type: str = ""
    entity_id: object = None


@dataclass
class Check:
    """One alert type's result: alerts to raise, and the occurrence keys that still hold
    (undismissed alerts of this type with any other key are resolved). `valid=None` keeps
    every existing alert of the type."""

    alert_type: str
    candidates: list[Candidate] = field(default_factory=list)
    valid: set[str] | None = field(default_factory=set)


def _day(d: date) -> str:
    return d.strftime("%d %b %Y")


def _days(n: int) -> str:
    return f"{n} day{'' if n == 1 else 's'}"


def _month_key(today: date) -> str:
    return today.strftime("%Y-%m")


# --- invoice alerts ------------------------------------------------------------------------


def _open_receivables(workspace: Workspace):
    return (
        annotate_status(report_invoices(workspace, SENT), workspace)
        .filter(outstanding_paise__gt=0, due_date__isnull=False)
        .values("id", "invoice_number", "party__display_name", "due_date", "outstanding_paise")
    )


def _invoice_checks(workspace: Workspace, today: date) -> list[Check]:
    week = Check("invoice_overdue_7")
    month = Check("invoice_overdue_30")
    large = Check("large_invoice_due_soon")
    low, high = OVERDUE_WARNING_DAYS
    for inv in _open_receivables(workspace):
        days_late = (today - inv["due_date"]).days
        party = inv["party__display_name"] or "Unknown party"
        number = inv["invoice_number"] or "(no number)"
        amount = format_inr(int(inv["outstanding_paise"]))
        common = {"entity_type": Entity.INVOICE, "entity_id": inv["id"]}

        if low <= days_late < OVERDUE_CRITICAL_DAYS:  # still relevant until it turns critical
            key = f"invoice_overdue_7:{inv['id']}"
            week.valid.add(key)
            if days_late <= high:
                week.candidates.append(
                    Candidate(
                        "invoice_overdue_7",
                        Severity.WARNING,
                        f"{party} — Invoice {number} is {_days(days_late)} overdue",
                        f"{amount} was due on {_day(inv['due_date'])}. "
                        "Consider sending a reminder.",
                        key,
                        **common,
                    )
                )
        elif days_late >= OVERDUE_CRITICAL_DAYS:
            key = f"invoice_overdue_30:{inv['id']}"
            month.valid.add(key)
            month.candidates.append(
                Candidate(
                    "invoice_overdue_30",
                    Severity.CRITICAL,
                    f"{party} — Invoice {number} is {_days(days_late)} overdue",
                    f"{amount} has been outstanding for {_days(days_late)}. "
                    "Immediate follow-up needed.",
                    key,
                    **common,
                )
            )
        elif (
            0 <= -days_late <= LARGE_DUE_WITHIN_DAYS
            and inv["outstanding_paise"] > LARGE_INVOICE_PAISE
        ):
            due_in = -days_late
            key = f"large_invoice_due_soon:{inv['id']}:{inv['due_date'].isoformat()}"
            large.valid.add(key)
            when = "today" if due_in == 0 else f"in {_days(due_in)}"
            large.candidates.append(
                Candidate(
                    "large_invoice_due_soon",
                    Severity.INFO,
                    f"{amount} due from {party} {when}",
                    f"Invoice {number} is due on {_day(inv['due_date'])}. "
                    "Confirm receipt with client.",
                    key,
                    **common,
                )
            )
    return [week, month, large]


# --- workspace-level alerts ----------------------------------------------------------------


def _revenue_drop(workspace: Workspace, today: date) -> Check:
    check = Check("revenue_drop")
    mtd = month_to_date_revenue(workspace, today)
    change = mtd["change_percent"]
    if change is None or change >= -REVENUE_DROP_PERCENT:
        return check
    key = f"revenue_drop:{_month_key(today)}"
    check.valid.add(key)
    check.candidates.append(
        Candidate(
            "revenue_drop",
            Severity.WARNING,
            f"Revenue is down {abs(change):.0f}% this month",
            f"{format_inr(mtd['this_month_paise'])} vs {format_inr(mtd['last_month_paise'])} "
            "by the same day last month. Review which clients haven't been invoiced recently.",
            key,
            Entity.WORKSPACE,
            workspace.id,
        )
    )
    return check


def _clients_not_invoiced(workspace: Workspace, today: date) -> Check:
    check = Check("client_not_invoiced")
    cutoff = today - timedelta(days=CLIENT_QUIET_DAYS)
    quiet = sorted(
        (
            c
            for c in customer_summaries(workspace)
            if c["lifetime_revenue_paise"] > 0
            and c["last_invoice_date"]
            and c["last_invoice_date"] < cutoff
        ),
        key=lambda c: (-c["lifetime_revenue_paise"], c["party_name"]),
    )
    for rank, c in enumerate(quiet):
        key = f"client_not_invoiced:{c['party_id']}:{c['last_invoice_date'].isoformat()}"
        check.valid.add(key)
        if rank < CLIENT_QUIET_MAX:
            days = (today - c["last_invoice_date"]).days
            check.candidates.append(
                Candidate(
                    "client_not_invoiced",
                    Severity.INFO,
                    f"{c['party_name']} hasn't been invoiced in {_days(days)}",
                    f"Last invoice was on {_day(c['last_invoice_date'])}. "
                    "Time to follow up or send a new invoice.",
                    key,
                    Entity.PARTY,
                    c["party_id"],
                )
            )
    return check


def _estimates_not_converted(workspace: Workspace, today: date) -> Check:
    check = Check("estimate_not_converted")
    zone = ZoneInfo(workspace.timezone)
    rows = (
        Estimate.objects.filter(workspace=workspace)
        .annotate(status=estimate_status_annotation(today))
        .filter(status="accepted")
        .values("id", "estimate_number", "party__display_name", "accepted_at")
    )
    for row in rows:
        accepted_on = row["accepted_at"].astimezone(zone).date()
        if (today - accepted_on).days < ESTIMATE_WAIT_DAYS:
            continue
        key = f"estimate_not_converted:{row['id']}"
        check.valid.add(key)
        check.candidates.append(
            Candidate(
                "estimate_not_converted",
                Severity.WARNING,
                f"Accepted estimate not yet invoiced — {row['party__display_name'] or 'no party'}",
                f"Estimate {row['estimate_number'] or '(no number)'} was accepted on "
                f"{_day(accepted_on)}. Convert it to an invoice to get paid.",
                key,
                Entity.ESTIMATE,
                row["id"],
            )
        )
    return check


def _concentration(workspace: Workspace, today: date) -> Check:
    check = Check("concentration_risk")
    parties = revenue_by_party(workspace, today - timedelta(days=365), today)
    total = sum(p["revenue_paise"] for p in parties)
    if not total:
        return check
    top = parties[0]
    share = top["revenue_paise"] * 100 / total
    if share <= CONCENTRATION_PERCENT:
        return check
    check.valid = None  # still concentrated: keep any open alert
    if BusinessAlert.objects.filter(
        workspace=workspace, alert_type="concentration_risk", is_dismissed=False
    ).exists():
        return check
    check.candidates.append(
        Candidate(
            "concentration_risk",
            Severity.WARNING,
            f"{top['party_name']} is {share:.0f}% of your annual revenue",
            "High client concentration is a business risk. Consider diversifying your client base.",
            f"concentration_risk:{_month_key(today)}",
            Entity.PARTY,
            top["party_id"],
        )
    )
    return check


def _cash_flow(workspace: Workspace, today: date) -> Check:
    check = Check("cash_flow_warning")
    if workspace.opening_cash_balance_updated_at is None:
        return check
    try:
        summary = cashflow.forecast_90_days(workspace)["summary"]
    except cashflow.OpeningBalanceRequired:
        return check
    if summary["minimum_balance_paise"] >= 0:
        return check
    low_date = date.fromisoformat(summary["minimum_balance_date"])
    key = f"cash_flow_warning:{low_date.isoformat()}"
    check.valid.add(key)
    check.candidates.append(
        Candidate(
            "cash_flow_warning",
            Severity.CRITICAL,
            f"Projected cash shortfall on {_day(low_date)}",
            f"Your forecast shows a negative cash balance of "
            f"{format_inr(-summary['minimum_balance_paise'])} on {_day(low_date)}. "
            "Review upcoming payables and chase overdue receivables.",
            key,
            Entity.WORKSPACE,
            workspace.id,
        )
    )
    return check


def _gst_quarter(workspace: Workspace, today: date) -> Check:
    check = Check("gst_quarter_closing")
    q_start, q_end = gst_quarter(today)
    days_left = (q_end - today).days
    if days_left > GST_CLOSING_DAYS:
        return check
    key = f"gst_quarter_closing:{q_start.isoformat()}"
    check.valid.add(key)
    liability = gst_summary(workspace, q_start, today)["net_liability_paise"]
    estimate = (
        f"Your estimated GST liability is {format_inr(liability)}."
        if liability >= 0
        else f"You have an estimated net input credit of {format_inr(-liability)}."
    )
    check.candidates.append(
        Candidate(
            "gst_quarter_closing",
            Severity.INFO,
            "GST quarter closes today"
            if days_left == 0
            else f"GST quarter closes in {_days(days_left)}",
            f"Quarter ends {_day(q_end)}. {estimate} Consult your CA for GSTR-1 filing.",
            key,
            Entity.WORKSPACE,
            workspace.id,
        )
    )
    return check


# --- runner ----------------------------------------------------------------------------------


def _checks(workspace: Workspace, today: date) -> list[Check]:
    return [
        *_invoice_checks(workspace, today),
        _revenue_drop(workspace, today),
        _clients_not_invoiced(workspace, today),
        _estimates_not_converted(workspace, today),
        _concentration(workspace, today),
        _cash_flow(workspace, today),
        _gst_quarter(workspace, today),
    ]


def generate_alerts(workspace_id) -> dict:
    """Raise new alerts and resolve stale ones for one workspace.
    Returns {created, skipped, resolved, types_generated}."""
    workspace = resolve_workspace(workspace_id)
    today = workspace_today(workspace)
    checks = _checks(workspace, today)
    existing = set(
        BusinessAlert.objects.filter(workspace=workspace).values_list("dedupe_key", flat=True)
    )
    now = timezone.now()
    created, skipped, resolved, types = 0, 0, 0, []

    for check in checks:
        if check.valid is not None:
            resolved += (
                BusinessAlert.objects.filter(
                    workspace=workspace, alert_type=check.alert_type, is_dismissed=False
                )
                .exclude(dedupe_key__in=check.valid)
                .update(is_dismissed=True, dismissed_at=now, dismissed_by=None)
            )
        made = 0
        for c in check.candidates:
            if c.dedupe_key in existing:
                skipped += 1
                continue
            try:
                with transaction.atomic():
                    BusinessAlert.objects.create(
                        workspace=workspace,
                        alert_type=c.alert_type,
                        severity=c.severity,
                        title=c.title[:255],
                        body=c.body,
                        entity_type=c.entity_type,
                        entity_id=c.entity_id,
                        dedupe_key=c.dedupe_key,
                    )
            except IntegrityError:  # a concurrent run created it first
                skipped += 1
                continue
            existing.add(c.dedupe_key)
            made += 1
        created += made
        if made:
            types.append(check.alert_type)
    return {"created": created, "skipped": skipped, "resolved": resolved, "types_generated": types}


def generate_all_alerts() -> dict:
    """generate_alerts() for every workspace; one failure doesn't stop the rest."""
    created, workspaces, failed = 0, 0, []
    for workspace in Workspace.objects.order_by("created_at", "id").iterator():
        try:
            result = generate_alerts(workspace)
        except Exception:
            logger.exception("Alert generation failed for workspace %s", workspace.pk)
            failed.append(str(workspace.pk))
            continue
        created += result["created"]
        workspaces += 1
    return {"created": created, "workspaces": workspaces, "failed": failed}


def generate_if_due(workspace: Workspace) -> None:
    """Run generation once per workspace per day (the dashboard calls this), so alerts exist
    even before the daily job has been scheduled. Errors are logged, never raised."""
    key = f"alerts-generated:{workspace.pk}:{workspace_today(workspace).isoformat()}"
    if not cache.add(key, True, timeout=26 * 3600):
        return
    try:
        generate_alerts(workspace)
    except Exception:
        cache.delete(key)
        logger.exception("Alert generation failed for workspace %s", workspace.pk)


def active_alerts(workspace: Workspace, *, severity=None, entity_type=None, alert_type=None):
    """Undismissed alerts: critical, warning, info; newest first within each."""
    qs = BusinessAlert.objects.filter(workspace=workspace, is_dismissed=False)
    if severity:
        qs = qs.filter(severity=severity)
    if entity_type:
        qs = qs.filter(entity_type=entity_type)
    if alert_type:
        qs = qs.filter(alert_type=alert_type)
    rank = Case(
        *(When(severity=s, then=Value(r)) for s, r in SEVERITY_RANK.items()),
        output_field=IntegerField(),
    )
    return qs.annotate(severity_rank=rank).order_by("severity_rank", "-created_at", "id")
