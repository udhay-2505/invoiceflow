"""Per-party financial intelligence (Phase 17C): customer / vendor profiles, risk flags and
client rankings. Everything is aggregated per party in a few grouped queries (never one
query per party), over the reports' invoice scope (services/analytics.report_invoices):
confirmed, non-archived INR invoices.

Definitions
- An invoice's "paid on" date is its latest payment date, once it's fully paid.
- Days to pay = paid on − invoice date, averaged over fully paid invoices.
- Overdue incident = an invoice fully paid after its due date.
"""

from __future__ import annotations

from datetime import date, timedelta

from django.db.models import (
    Avg,
    BigIntegerField,
    Count,
    DateField,
    DurationField,
    ExpressionWrapper,
    F,
    Max,
    Min,
    OuterRef,
    Q,
    Subquery,
    Sum,
)
from django.db.models.functions import Coalesce

from apps.estimates.models import Estimate
from apps.invoices.services import annotate_status, workspace_today
from apps.parties.models import Party
from apps.payments.models import Payment
from apps.workspaces.models import Workspace
from services.analytics import (
    RECEIVED,
    SENT,
    by_month,
    monthly_revenue_trend,
    percent,
    report_invoices,
    report_payments,
    resolve_workspace,
    shift_month,
)

SLOW_PAYER_DAYS = 45
CHURN_DAYS = 180
HIGH_RISK_OVERDUE_DAYS = 30
CONCENTRATION_PERCENT = 40
FAST_PAYER_DAYS = 15
TOP_N = 10

RISK_FLAGS = ("slow_payer", "churned", "high_risk_overdue", "concentrated", "never_paid")


def _paid_on():
    """Latest payment date of an invoice (meaningful once it's fully paid)."""
    return Subquery(
        Payment.objects.filter(invoice=OuterRef("pk"), workspace=OuterRef("workspace"))
        .order_by()
        .values("invoice")
        .annotate(last=Max("payment_date"))
        .values("last"),
        output_field=DateField(),
    )


def _zero(field, condition=None):
    return Coalesce(Sum(field, filter=condition), 0, output_field=BigIntegerField())


def _days(value: timedelta | None) -> float | None:
    return None if value is None else round(value.total_seconds() / 86400, 1)


def _iso(value: date | None) -> str | None:
    return value.isoformat() if value else None


def _party_rows(workspace: Workspace, direction: str, today: date, party_id=None) -> dict:
    """{party_id: aggregated metrics} for invoices of one direction."""
    qs = annotate_status(report_invoices(workspace, direction), workspace).annotate(
        paid_on=_paid_on()
    )
    if party_id is not None:
        qs = qs.filter(party_id=party_id)
    paid = Q(payment_status="paid")
    days_to_pay = ExpressionWrapper(F("paid_on") - F("doc_date"), output_field=DurationField())
    month_start = today.replace(day=1)
    rows = (
        qs.values("party_id", "party__display_name", "party__type")
        .annotate(
            total=_zero("total_paise"),
            count=Count("id"),
            paid_count=Count("id", filter=paid),
            avg_days=Avg(days_to_pay, filter=paid),
            late_count=Count(
                "id", filter=paid & Q(due_date__isnull=False, paid_on__gt=F("due_date"))
            ),
            first_invoice=Min("doc_date"),
            last_invoice=Max("doc_date"),
            outstanding=_zero("outstanding_paise"),
            overdue=_zero("outstanding_paise", Q(timing_status="overdue")),
            overdue_30=_zero(
                "outstanding_paise",
                Q(
                    timing_status="overdue",
                    due_date__lte=today - timedelta(days=HIGH_RISK_OVERDUE_DAYS),
                ),
            ),
            revenue_12m=_zero("total_paise", Q(doc_date__gt=today - timedelta(days=365))),
            this_month=_zero("total_paise", Q(doc_date__gte=month_start)),
        )
        .order_by()
    )
    return {row["party_id"]: row for row in rows}


def _last_payments(workspace: Workspace, direction: str, party_id=None) -> dict:
    """{party_id: (last payment date, payment count)}."""
    qs = report_payments(workspace).filter(invoice__direction=direction, invoice__is_archived=False)
    if party_id is not None:
        qs = qs.filter(invoice__party_id=party_id)
    rows = (
        qs.values("invoice__party_id").annotate(last=Max("payment_date"), n=Count("id")).order_by()
    )
    return {row["invoice__party_id"]: (row["last"], row["n"]) for row in rows}


def _estimate_stats(workspace: Workspace, party_id=None) -> dict:
    """{party_id: (estimate count, conversion % or None)}. Conversion = accepted (or
    converted) ÷ estimates offered (sent, accepted or converted)."""
    accepted = Q(accepted_at__isnull=False) | Q(converted_invoice__isnull=False)
    qs = Estimate.objects.filter(workspace=workspace, party__isnull=False)
    if party_id is not None:
        qs = qs.filter(party_id=party_id)
    rows = (
        qs.values("party_id")
        .annotate(
            n=Count("id"),
            offered=Count("id", filter=Q(sent_at__isnull=False) | accepted),
            accepted=Count("id", filter=accepted),
        )
        .order_by()
    )
    return {
        row["party_id"]: (
            row["n"],
            percent(row["accepted"], row["offered"]) if row["offered"] else None,
        )
        for row in rows
    }


def _workspace_revenue_12m(workspace: Workspace, today: date) -> int:
    total = (
        report_invoices(workspace, SENT)
        .filter(doc_date__gt=today - timedelta(days=365))
        .aggregate(total=_zero("total_paise"))["total"]
    )
    return int(total)


def risk_flags(
    row: dict, payments: tuple | None, workspace_revenue_12m: int, today: date
) -> list[str]:
    flags = []
    avg = _days(row["avg_days"])
    if avg is not None and avg > SLOW_PAYER_DAYS:
        flags.append("slow_payer")
    if row["last_invoice"] and row["last_invoice"] < today - timedelta(days=CHURN_DAYS):
        flags.append("churned")
    if row["overdue_30"] > 0:
        flags.append("high_risk_overdue")
    if (
        workspace_revenue_12m
        and row["revenue_12m"] * 100 > workspace_revenue_12m * CONCENTRATION_PERCENT
    ):
        flags.append("concentrated")
    if row["outstanding"] > 0 and not (payments and payments[1]):
        flags.append("never_paid")  # owes money and has never paid anything
    return flags


def _customer(row, payments, estimates, workspace_revenue, today) -> dict:
    count = row["count"] if row else 0
    total = int(row["total"]) if row else 0
    est_count, conversion = estimates or (0, None)
    return {
        "lifetime_revenue_paise": total,
        "invoice_count": count,
        "avg_invoice_value_paise": total // count if count else 0,
        "avg_days_to_pay": _days(row["avg_days"]) if row else None,
        "paid_invoice_count": row["paid_count"] if row else 0,
        "overdue_incident_count": row["late_count"] if row else 0,
        "first_invoice_date": _iso(row["first_invoice"]) if row else None,
        "last_invoice_date": _iso(row["last_invoice"]) if row else None,
        "last_payment_date": _iso(payments[0]) if payments else None,
        "outstanding_paise": int(row["outstanding"]) if row else 0,
        "overdue_paise": int(row["overdue"]) if row else 0,
        "estimate_count": est_count,
        "estimate_conversion_rate": conversion,
        "risk_flags": risk_flags(row, payments, workspace_revenue, today) if row else [],
    }


def _vendor(row) -> dict:
    count = row["count"] if row else 0
    total = int(row["total"]) if row else 0
    return {
        "lifetime_spend_paise": total,
        "invoice_count": count,
        "avg_invoice_value_paise": total // count if count else 0,
        "avg_days_we_pay": _days(row["avg_days"]) if row else None,
        "last_invoice_date": _iso(row["last_invoice"]) if row else None,
        "outstanding_paise": int(row["outstanding"]) if row else 0,
    }


def _monthly_invoiced(workspace: Workspace, party_id, today: date, months: int = 6) -> list:
    """Sent-invoice value per calendar month for one party (sparkline), oldest first."""
    year, month = shift_month(today.year, today.month, -(months - 1))
    start = date(year, month, 1)
    found = by_month(
        report_invoices(workspace, SENT).filter(
            party_id=party_id, doc_date__gte=start, doc_date__lte=today
        ),
        "doc_date",
        "total_paise",
    )
    trend = monthly_revenue_trend(workspace, months, as_of=today)  # labels for the window
    return [
        {"month_label": m["month_label"], "total_paise": found.get((m["year"], m["month"]), 0)}
        for m in trend
    ]


def party_financial_profile(workspace_id, party_id) -> dict:
    """Customer metrics (from sent invoices) and vendor metrics (from received invoices)
    for one party. Raises Party.DoesNotExist when it isn't in the workspace."""
    workspace = resolve_workspace(workspace_id)
    party = Party.objects.get(pk=party_id, workspace=workspace)
    today = workspace_today(workspace)
    customer = _party_rows(workspace, SENT, today, party.id).get(party.id)
    vendor = _party_rows(workspace, RECEIVED, today, party.id).get(party.id)
    profile = _customer(
        customer,
        _last_payments(workspace, SENT, party.id).get(party.id),
        _estimate_stats(workspace, party.id).get(party.id),
        _workspace_revenue_12m(workspace, today),
        today,
    )
    profile["monthly_invoiced"] = _monthly_invoiced(workspace, party.id, today)
    return {
        "party": {"id": str(party.id), "name": party.display_name, "type": party.type},
        "as_of": today.isoformat(),
        "as_customer": profile,
        "as_vendor": _vendor(vendor),
    }


def client_rankings(workspace_id) -> dict:
    """Customers ranked several ways (sent invoices only)."""
    workspace = resolve_workspace(workspace_id)
    today = workspace_today(workspace)
    rows = _party_rows(workspace, SENT, today)
    payments = _last_payments(workspace, SENT)
    workspace_revenue = _workspace_revenue_12m(workspace, today)

    customers = []
    for party_id, row in rows.items():
        avg = _days(row["avg_days"])
        customers.append(
            {
                "party_id": str(party_id),
                "party_name": row["party__display_name"],
                "party_type": row["party__type"],
                "lifetime_revenue_paise": int(row["total"]),
                "invoice_count": row["count"],
                "avg_days_to_pay": avg,
                "paid_invoice_count": row["paid_count"],
                "outstanding_paise": int(row["outstanding"]),
                "overdue_paise": int(row["overdue"]),
                "first_invoice_date": _iso(row["first_invoice"]),
                "last_invoice_date": _iso(row["last_invoice"]),
                "this_month_paise": int(row["this_month"]),
                "risk_flags": risk_flags(row, payments.get(party_id), workspace_revenue, today),
                "_first": row["first_invoice"],
                "_last": row["last_invoice"],
            }
        )

    def pick(c, *keys):
        return {k: c[k] for k in ("party_id", "party_name", *keys)}

    by_revenue = sorted(customers, key=lambda c: (-c["lifetime_revenue_paise"], c["party_name"]))
    reliable = sorted(
        (c for c in customers if c["paid_invoice_count"] and c["avg_days_to_pay"] is not None),
        key=lambda c: (c["avg_days_to_pay"], -c["paid_invoice_count"], c["party_name"]),
    )
    at_risk = sorted(
        (c for c in customers if c["risk_flags"]),
        key=lambda c: (-c["overdue_paise"], -c["outstanding_paise"], c["party_name"]),
    )
    churn_cutoff = today - timedelta(days=CHURN_DAYS)
    churned = sorted(
        (c for c in customers if c["_last"] and c["_last"] < churn_cutoff),
        key=lambda c: (-c["lifetime_revenue_paise"], c["party_name"]),
    )
    month_start = today.replace(day=1)
    new = sorted(
        (c for c in customers if c["_first"] and c["_first"] >= month_start),
        key=lambda c: (c["first_invoice_date"], c["party_name"]),
    )
    return {
        "as_of": today.isoformat(),
        "by_revenue": [
            pick(c, "party_type", "lifetime_revenue_paise", "invoice_count", "avg_days_to_pay")
            for c in by_revenue[:TOP_N]
        ],
        "most_reliable": [
            {
                **pick(c, "avg_days_to_pay", "paid_invoice_count"),
                "fast_payer": c["avg_days_to_pay"] < FAST_PAYER_DAYS,
            }
            for c in reliable[:TOP_N]
        ],
        "at_risk": [pick(c, "risk_flags", "overdue_paise", "outstanding_paise") for c in at_risk],
        "churned": [pick(c, "last_invoice_date", "lifetime_revenue_paise") for c in churned],
        "new_this_month": [
            {**pick(c, "first_invoice_date"), "total_paise": c["this_month_paise"]} for c in new
        ],
    }


def customer_summaries(workspace_id) -> list[dict]:
    """Every customer (party with sent invoices): lifetime revenue and last invoice date."""
    workspace = resolve_workspace(workspace_id)
    today = workspace_today(workspace)
    return [
        {
            "party_id": party_id,
            "party_name": row["party__display_name"],
            "lifetime_revenue_paise": int(row["total"]),
            "last_invoice_date": row["last_invoice"],
        }
        for party_id, row in _party_rows(workspace, SENT, today).items()
    ]
