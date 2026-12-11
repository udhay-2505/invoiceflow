"""Financial calculation engine (Phase 17A). Every report and KPI aggregation lives here.

Rules (CLAUDE_REFERENCE.md):
- Money is returned as integer paise, never float or string.
- Every query is scoped to one workspace; pending-review invoices are never included.
- Aggregation happens in the database (Sum / Count / Subquery). Python only zero-fills
  periods and formats the aggregated rows.
- Payment status / outstanding come from the status engine (utils/status.py).

Vocabulary: a "sent" invoice is one this business issued to a customer (a receivable,
Invoice.direction == "incoming"); a "received" invoice is a supplier's bill (a payable,
direction == "outgoing").

Report scope: confirmed, non-archived INR invoices. Amounts in other currencies are never
converted, so they're left out of ₹ totals rather than added up as if they were rupees.
Cash movements (payments) count even when their invoice was archived later: that money
really moved.

Dates: an invoice belongs to the period of its invoice_date (falling back to the day it was
created, in the workspace's timezone, when the document had no date). "Today" is always
the workspace's today.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.contrib.postgres.aggregates import ArrayAgg
from django.db.models import (
    Avg,
    BigIntegerField,
    Case,
    CharField,
    Count,
    DateField,
    DurationField,
    Exists,
    ExpressionWrapper,
    F,
    Min,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce, Least, TruncDate, TruncMonth

from apps.estimates.models import Estimate
from apps.invoices.models import Invoice, InvoiceLineItem
from apps.invoices.services import annotate_status, workspace_today
from apps.parties.models import Party
from apps.payments.models import Payment
from apps.workspaces.models import Workspace
from utils.status import due_soon_cutoff, estimate_status_annotation, status_annotations

SENT = Invoice.Direction.INCOMING  # issued by us: receivable
RECEIVED = Invoice.Direction.OUTGOING  # supplier bill: payable
REPORT_CURRENCY = "INR"

# --- Fiscal year / period helpers --------------------------------------------------


def current_fiscal_year(as_of: date | None = None) -> tuple[date, date]:
    """(start, end) of the Indian fiscal year (1 Apr – 31 Mar) containing `as_of`."""
    d = as_of or date.today()
    if d.month >= 4:
        return date(d.year, 4, 1), date(d.year + 1, 3, 31)
    return date(d.year - 1, 4, 1), date(d.year, 3, 31)


def fiscal_year_for(year: int) -> tuple[date, date]:
    """The fiscal year starting in April of `year` (FY 2026-27 -> fiscal_year_for(2026))."""
    return date(year, 4, 1), date(year + 1, 3, 31)


def _month_end(d: date) -> date:
    return (d.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)


def shift_month(year: int, month: int, offset: int) -> tuple[int, int]:
    index = year * 12 + (month - 1) + offset
    return index // 12, index % 12 + 1


# --- dashboard periods ---------------------------------------------------------------------

PERIODS = ("weekly", "monthly", "yearly", "fiscal_year")
DEFAULT_PERIOD = "monthly"


def normalize_period(period: str | None) -> str:
    """One of PERIODS; anything else (including None) is the default, monthly."""
    return period if period in PERIODS else DEFAULT_PERIOD


def fiscal_year_label(start_year: int) -> str:
    """fiscal_year_label(2026) -> "FY 2026–27"."""
    return f"FY {start_year}–{(start_year + 1) % 100:02d}"


def resolve_period(period: str | None, today: date | None = None) -> tuple[date, date]:
    """(start, end) of the whole period containing `today`: the Monday–Sunday week, the
    calendar month, the calendar year or the Indian fiscal year (Apr–Mar). An unknown
    period is the current month."""
    today = today or date.today()
    period = normalize_period(period)
    if period == "weekly":
        start = today - timedelta(days=today.weekday())  # Monday
        return start, start + timedelta(days=6)
    if period == "yearly":
        return date(today.year, 1, 1), date(today.year, 12, 31)
    if period == "fiscal_year":
        return current_fiscal_year(today)
    return today.replace(day=1), _month_end(today)


def previous_period(period: str | None, start: date) -> tuple[date, date]:
    """The period of the same kind just before the one starting on `start`."""
    period = normalize_period(period)
    if period == "weekly":
        return start - timedelta(days=7), start - timedelta(days=1)
    if period == "yearly":
        return date(start.year - 1, 1, 1), date(start.year - 1, 12, 31)
    if period == "fiscal_year":
        return fiscal_year_for(start.year - 1)
    year, month = shift_month(start.year, start.month, -1)
    first = date(year, month, 1)
    return first, _month_end(first)


def period_labels(period: str | None, start: date) -> tuple[str, str]:
    """(period_label, comparison_label), e.g. ("Dec 2026", "vs Nov 2026"),
    ("Week of 7 Dec", "vs prev week"), ("2026", "vs 2025"), ("FY 2026–27", "vs FY 2025–26")."""
    period = normalize_period(period)
    if period == "weekly":
        return f"Week of {start.day} {start:%b}", "vs prev week"
    if period == "yearly":
        return str(start.year), f"vs {start.year - 1}"
    if period == "fiscal_year":
        return fiscal_year_label(start.year), f"vs {fiscal_year_label(start.year - 1)}"
    prev_start, _ = previous_period(period, start)
    return f"{start:%b %Y}", f"vs {prev_start:%b %Y}"


def gst_quarter(as_of: date) -> tuple[date, date]:
    """GST quarter containing `as_of`: Apr–Jun, Jul–Sep, Oct–Dec or Jan–Mar."""
    first_month = ((as_of.month - 1) // 3) * 3 + 1  # calendar quarters line up with GST's
    start = date(as_of.year, first_month, 1)
    year, month = shift_month(start.year, start.month, 2)
    return start, _month_end(date(year, month, 1))


def previous_gst_quarter(as_of: date) -> tuple[date, date]:
    start, _ = gst_quarter(as_of)
    return gst_quarter(start - timedelta(days=1))


def months_between(date_from: date, date_to: date) -> list[tuple[int, int]]:
    """Every (year, month) from date_from's month to date_to's month, inclusive."""
    months = []
    year, month = date_from.year, date_from.month
    while (year, month) <= (date_to.year, date_to.month):
        months.append((year, month))
        year, month = shift_month(year, month, 1)
    return months


def month_label(year: int, month: int) -> str:
    return date(year, month, 1).strftime("%b %Y")


# --- Shared query building blocks ---------------------------------------------------


def resolve_workspace(workspace_id) -> Workspace:
    if isinstance(workspace_id, Workspace):
        return workspace_id
    return Workspace.objects.get(pk=workspace_id)


def _doc_date(workspace: Workspace):
    """The date an invoice belongs to: invoice_date, else its creation day (workspace tz)."""
    return Coalesce(
        "invoice_date",
        TruncDate("created_at", tzinfo=ZoneInfo(workspace.timezone)),
        output_field=DateField(),
    )


def report_invoices(workspace: Workspace, direction: str | None = None) -> QuerySet[Invoice]:
    """Confirmed, non-archived INR invoices of one workspace, annotated with `doc_date`."""
    qs = Invoice.objects.filter(
        workspace=workspace,
        review_status=Invoice.ReviewStatus.CONFIRMED,
        is_archived=False,
        currency=REPORT_CURRENCY,
    )
    if direction is not None:
        qs = qs.filter(direction=direction)
    return qs.annotate(doc_date=_doc_date(workspace))


def report_payments(workspace: Workspace) -> QuerySet[Payment]:
    """Payments on confirmed INR invoices (archived ones included: the money moved)."""
    return Payment.objects.filter(
        workspace=workspace,
        invoice__workspace=workspace,
        invoice__review_status=Invoice.ReviewStatus.CONFIRMED,
        invoice__currency=REPORT_CURRENCY,
    )


def _payments_subquery(as_of: date | None = None):
    """Per-invoice SUM(amount_paise) as a correlated subquery (never a row-multiplying
    join), optionally counting only payments made on or before `as_of`."""
    payments = Payment.objects.filter(invoice=OuterRef("pk"), workspace=OuterRef("workspace"))
    if as_of is not None:
        payments = payments.filter(payment_date__lte=as_of)
    per_invoice = payments.order_by().values("invoice").annotate(total=Sum("amount_paise"))
    return Coalesce(
        Subquery(per_invoice.values("total"), output_field=BigIntegerField()),
        Value(0),
        output_field=BigIntegerField(),
    )


def sum_paise(field, **conditions):
    condition = Q(**conditions) if conditions else None
    return Coalesce(Sum(field, filter=condition), 0, output_field=BigIntegerField())


def _count(**conditions):
    return Count("id", filter=Q(**conditions) if conditions else None)


def _days(value: timedelta | None) -> float | None:
    return None if value is None else round(value.total_seconds() / 86400, 1)


def percent(part: int, whole: int) -> float:
    return round(part * 100 / whole, 1) if whole else 0.0


def change_percent(current: int, previous: int) -> float | None:
    """% change from previous to current; None when there's nothing to compare with."""
    if previous <= 0:
        return None
    return round((current - previous) * 100 / previous, 1)


# --- Revenue / cost -------------------------------------------------------------------


def _invoice_summary(workspace: Workspace, direction: str, date_from: date, date_to: date):
    qs = annotate_status(
        report_invoices(workspace, direction).filter(
            doc_date__gte=date_from, doc_date__lte=date_to
        ),
        workspace,
    )
    totals = qs.aggregate(
        total=sum_paise("total_paise"),
        collected=sum_paise("amount_paid_paise"),
        # Per-invoice outstanding floored at 0 (status engine), so an overpayment on one
        # invoice never hides money still owed on another.
        outstanding=sum_paise("outstanding_paise"),
        invoice_count=_count(),
        paid_count=_count(payment_status="paid"),
        overdue_count=_count(timing_status="overdue"),
    )
    return {
        "total_paise": int(totals["total"]),
        "collected_paise": int(totals["collected"]),
        "outstanding_paise": int(totals["outstanding"]),
        "invoice_count": totals["invoice_count"],
        "paid_count": totals["paid_count"],
        "overdue_count": totals["overdue_count"],
    }


def revenue_summary(workspace_id, date_from: date, date_to: date) -> dict:
    """Sent invoices (receivables) dated in the period: value, collected, outstanding."""
    return _invoice_summary(resolve_workspace(workspace_id), SENT, date_from, date_to)


def cost_summary(workspace_id, date_from: date, date_to: date) -> dict:
    """Received invoices (supplier bills) dated in the period. Same shape as
    revenue_summary; `paid_paise` is an alias of `collected_paise` (money paid out)."""
    summary = _invoice_summary(resolve_workspace(workspace_id), RECEIVED, date_from, date_to)
    summary["paid_paise"] = summary["collected_paise"]
    return summary


# --- Aging ------------------------------------------------------------------------------

AGING_BUCKETS: list[tuple[str, str, int | None, int | None]] = [
    # (key, label, days_min, days_max) — days past due as of the report date
    ("current", "Current", None, 0),
    ("1_30", "1–30 days", 1, 30),
    ("31_60", "31–60 days", 31, 60),
    ("61_90", "61–90 days", 61, 90),
    ("90_plus", "90+ days", 91, None),
    ("no_due_date", "No due date", None, None),
]
AGING_KEYS = [key for key, *_ in AGING_BUCKETS]


def _aging_queryset(workspace: Workspace, direction: str, as_of: date):
    """Unpaid / partially paid invoices as of `as_of` (only invoices dated by then and
    payments made by then count), annotated with status fields and `bucket`."""
    cutoff = due_soon_cutoff(as_of, workspace.reminder_window_days)
    bucket = Case(
        When(due_date__isnull=True, then=Value("no_due_date")),
        When(due_date__gte=as_of, then=Value("current")),
        When(due_date__gte=as_of - timedelta(days=30), then=Value("1_30")),
        When(due_date__gte=as_of - timedelta(days=60), then=Value("31_60")),
        When(due_date__gte=as_of - timedelta(days=90), then=Value("61_90")),
        default=Value("90_plus"),
        output_field=CharField(),
    )
    return (
        report_invoices(workspace, direction)
        .filter(doc_date__lte=as_of)
        .annotate(amount_paid_paise=_payments_subquery(as_of))
        .annotate(**status_annotations(as_of, cutoff))
        .filter(payment_status__in=["unpaid", "partially_paid"])
        .annotate(bucket=bucket)
    )


def _aging(workspace_id, direction: str, as_of: date | None) -> list:
    workspace = resolve_workspace(workspace_id)
    as_of = as_of or workspace_today(workspace)
    rows = (
        _aging_queryset(workspace, direction, as_of)
        .values("bucket")
        .annotate(
            count=Count("id"),
            total=Sum("outstanding_paise"),
            ids=ArrayAgg("id", order_by=("due_date", "id")),
        )
        .order_by()
    )
    found = {row["bucket"]: row for row in rows}
    buckets = []
    for key, label, days_min, days_max in AGING_BUCKETS:
        row = found.get(key)
        buckets.append(
            {
                "key": key,
                "label": label,
                "days_min": days_min,
                "days_max": days_max,
                "count": row["count"] if row else 0,
                "total_paise": int(row["total"]) if row else 0,
                "invoice_ids": [str(pk) for pk in row["ids"]] if row else [],
            }
        )
    return buckets


def receivables_aging(workspace_id, as_of: date | None = None) -> list:
    """Unpaid / partial sent invoices bucketed by days past due (see AGING_BUCKETS)."""
    return _aging(workspace_id, SENT, as_of)


def payables_aging(workspace_id, as_of: date | None = None) -> list:
    """Same as receivables_aging, for received invoices (bills to pay)."""
    return _aging(workspace_id, RECEIVED, as_of)


def aging_invoices(
    workspace_id, direction: str, as_of: date | None = None, bucket: str = "90_plus", limit=100
) -> list:
    """The invoices in one aging bucket, most overdue first (for the "most urgent" list)."""
    workspace = resolve_workspace(workspace_id)
    as_of = as_of or workspace_today(workspace)
    rows = (
        _aging_queryset(workspace, direction, as_of)
        .filter(bucket=bucket)
        .order_by(F("due_date").asc(nulls_last=True), "id")
        .values(
            "id",
            "invoice_number",
            "party_id",
            "party__display_name",
            "doc_date",
            "due_date",
            "total_paise",
            "outstanding_paise",
        )[:limit]
    )
    return [
        {
            "id": str(row["id"]),
            "invoice_number": row["invoice_number"] or "",
            "party_id": str(row["party_id"]) if row["party_id"] else None,
            "party_name": row["party__display_name"] or "",
            "invoice_date": row["doc_date"].isoformat() if row["doc_date"] else None,
            "due_date": row["due_date"].isoformat() if row["due_date"] else None,
            "days_overdue": (as_of - row["due_date"]).days if row["due_date"] else None,
            "total_paise": int(row["total_paise"]),
            "outstanding_paise": int(row["outstanding_paise"]),
        }
        for row in rows
    ]


# --- Trends -----------------------------------------------------------------------------


def by_month(qs, date_field: str, amount_field: str) -> dict[tuple[int, int], int]:
    rows = (
        qs.annotate(month=TruncMonth(date_field, output_field=DateField()))
        .values("month")
        .annotate(total=Sum(amount_field))
        .order_by()
    )
    return {(row["month"].year, row["month"].month): int(row["total"] or 0) for row in rows}


def monthly_revenue_trend(workspace_id, months: int = 12, as_of: date | None = None) -> list:
    """The last `months` calendar months up to as_of's month (included), oldest first.
    `as_of` defaults to the workspace's today."""
    workspace = resolve_workspace(workspace_id)
    today = as_of or workspace_today(workspace)
    year, month = shift_month(today.year, today.month, -(months - 1))
    start, end = date(year, month, 1), _month_end(today)

    def invoiced(direction):
        qs = report_invoices(workspace, direction).filter(doc_date__gte=start, doc_date__lte=end)
        return by_month(qs, "doc_date", "total_paise")

    revenue, cost = invoiced(SENT), invoiced(RECEIVED)
    collected = by_month(
        report_payments(workspace).filter(
            invoice__direction=SENT, payment_date__gte=start, payment_date__lte=end
        ),
        "payment_date",
        "amount_paise",
    )
    return [
        {
            "year": y,
            "month": m,
            "month_label": month_label(y, m),
            "revenue_paise": revenue.get((y, m), 0),
            "collected_paise": collected.get((y, m), 0),
            "cost_paise": cost.get((y, m), 0),
        }
        for y, m in months_between(start, end)
    ]


# --- Collection timeliness / revenue mix (health score inputs, Phase 17C) ------------------


def on_time_collection(workspace_id, direction: str, date_from: date, date_to: date) -> dict:
    """Invoices due in [date_from, date_to] (dated by date_to): their value, and how much of
    it was paid on or before each invoice's due date (capped at the invoice total).
    For sent invoices that's how well customers pay us; for received ones, how well we pay.
    Also counts invoices, of any due date, still unpaid 30+ days after it as of date_to."""
    workspace = resolve_workspace(workspace_id)
    on_time = Coalesce(
        Subquery(
            Payment.objects.filter(
                invoice=OuterRef("pk"),
                workspace=OuterRef("workspace"),
                payment_date__lte=OuterRef("due_date"),
            )
            .order_by()
            .values("invoice")
            .annotate(total=Sum("amount_paise"))
            .values("total"),
            output_field=BigIntegerField(),
        ),
        Value(0),
        output_field=BigIntegerField(),
    )
    due = (
        report_invoices(workspace, direction)
        .filter(due_date__gte=date_from, due_date__lte=date_to, doc_date__lte=date_to)
        .annotate(on_time_paid=Least(on_time, F("total_paise")))
        .aggregate(
            count=Count("id"),
            value=sum_paise("total_paise"),
            on_time=sum_paise("on_time_paid"),
        )
    )
    overdue_30 = (
        _aging_queryset(workspace, direction, date_to)
        .filter(due_date__lte=date_to - timedelta(days=30))
        .count()
    )
    return {
        "invoice_count": due["count"],
        "due_value_paise": int(due["value"]),
        "on_time_paise": int(due["on_time"]),
        "on_time_percent": percent(int(due["on_time"]), int(due["value"]))
        if due["count"]
        else None,
        "overdue_30_count": overdue_30,
    }


def revenue_by_party(workspace_id, date_from: date, date_to: date) -> list:
    """Sent-invoice revenue per party in the period, largest first."""
    workspace = resolve_workspace(workspace_id)
    rows = (
        report_invoices(workspace, SENT)
        .filter(doc_date__gte=date_from, doc_date__lte=date_to)
        .values("party_id", "party__display_name")
        .annotate(total=Sum("total_paise"))
        .order_by("-total", "party__display_name")
    )
    return [
        {
            "party_id": str(row["party_id"]),
            "party_name": row["party__display_name"],
            "revenue_paise": int(row["total"]),
        }
        for row in rows
    ]


def customer_count(workspace_id) -> int:
    """Parties ever invoiced (sent invoices in report scope)."""
    workspace = resolve_workspace(workspace_id)
    return report_invoices(workspace, SENT).values("party_id").distinct().count()


# --- GST ----------------------------------------------------------------------------------


def _gst_side(workspace: Workspace, direction: str, date_from: date, date_to: date) -> list:
    invoices = report_invoices(workspace, direction).filter(
        doc_date__gte=date_from, doc_date__lte=date_to
    )
    by_rate = (
        InvoiceLineItem.objects.filter(workspace=workspace, invoice__in=invoices.values("pk"))
        .values("tax_rate_bps")
        .annotate(
            taxable=Sum(F("subtotal_paise") - F("discount_paise")),
            tax=Sum("tax_amount_paise"),
        )
        .order_by("tax_rate_bps")
    )
    rows = [
        {
            "rate_bps": row["tax_rate_bps"],
            "rate_percent": row["tax_rate_bps"] / 100,
            "taxable_paise": int(row["taxable"] or 0),
            "tax_paise": int(row["tax"] or 0),
        }
        for row in by_rate
    ]
    # Uploaded invoices carry header totals only (no lines), so their rate is unknown.
    header_only = (
        invoices.annotate(has_lines=Exists(InvoiceLineItem.objects.filter(invoice=OuterRef("pk"))))
        .filter(has_lines=False)
        .aggregate(
            count=Count("id"),
            tax=sum_paise("tax_amount_paise"),
            taxable=sum_paise(F("total_paise") - F("tax_amount_paise")),
        )
    )
    if header_only["count"]:
        rows.append(
            {
                "rate_bps": None,
                "rate_percent": None,  # "rate not itemised"
                "taxable_paise": int(header_only["taxable"]),
                "tax_paise": int(header_only["tax"]),
            }
        )
    return rows


def gst_summary(workspace_id, date_from: date, date_to: date) -> dict:
    """GST collected on sent invoices (output) and paid on received invoices (input), by
    rate, from line items. Invoices without lines appear as a rate_percent=None row."""
    workspace = resolve_workspace(workspace_id)
    output_gst = _gst_side(workspace, SENT, date_from, date_to)
    input_gst = _gst_side(workspace, RECEIVED, date_from, date_to)
    output_total = sum(row["tax_paise"] for row in output_gst)
    input_total = sum(row["tax_paise"] for row in input_gst)
    return {
        "output_gst": output_gst,
        "input_gst": input_gst,
        "output_tax_paise": output_total,
        "input_tax_paise": input_total,
        "net_liability_paise": output_total - input_total,
    }


# --- Cash flow ----------------------------------------------------------------------------


def cash_flow_actual(workspace_id, date_from: date, date_to: date) -> dict:
    """Money that actually moved: payments received on sent invoices (in) and payments
    made on received invoices (out), by payment_date."""
    workspace = resolve_workspace(workspace_id)
    payments = report_payments(workspace).filter(
        payment_date__gte=date_from, payment_date__lte=date_to
    )
    totals = payments.aggregate(
        cash_in=sum_paise("amount_paise", invoice__direction=SENT),
        cash_out=sum_paise("amount_paise", invoice__direction=RECEIVED),
    )
    rows = (
        payments.annotate(month=TruncMonth("payment_date", output_field=DateField()))
        .values("month")
        .annotate(
            cash_in=sum_paise("amount_paise", invoice__direction=SENT),
            cash_out=sum_paise("amount_paise", invoice__direction=RECEIVED),
        )
        .order_by()
    )
    found = {(r["month"].year, r["month"].month): r for r in rows}
    by_month = []
    for y, m in months_between(date_from, date_to):
        row = found.get((y, m))
        cash_in = int(row["cash_in"]) if row else 0
        cash_out = int(row["cash_out"]) if row else 0
        by_month.append(
            {
                "year": y,
                "month": m,
                "month_label": month_label(y, m),
                "cash_in_paise": cash_in,
                "cash_out_paise": cash_out,
                "net_paise": cash_in - cash_out,
            }
        )
    cash_in, cash_out = int(totals["cash_in"]), int(totals["cash_out"])
    return {
        "cash_in_paise": cash_in,
        "cash_out_paise": cash_out,
        "net_paise": cash_in - cash_out,
        "by_month": by_month,
    }


# --- Party statement ----------------------------------------------------------------------


def party_statement(workspace_id, party_id, date_from: date, date_to: date) -> dict:
    """Ledger of one party's invoices and payments in the period.

    Balance = what the party owes us (positive) or we owe them (negative):
      sent invoice -> debit,  payment received on it -> credit
      supplier bill -> credit, payment made on it    -> debit
    Raises Party.DoesNotExist when the party isn't in this workspace.
    """
    workspace = resolve_workspace(workspace_id)
    party = Party.objects.get(pk=party_id, workspace=workspace)
    invoices = report_invoices(workspace).filter(party=party)
    payments = Payment.objects.filter(
        workspace=workspace,
        invoice__in=Invoice.objects.filter(
            workspace=workspace,
            party=party,
            review_status=Invoice.ReviewStatus.CONFIRMED,
            is_archived=False,
            currency=REPORT_CURRENCY,
        ).values("pk"),
    )

    inv_before = invoices.filter(doc_date__lt=date_from).aggregate(
        debit=sum_paise("total_paise", direction=SENT),
        credit=sum_paise("total_paise", direction=RECEIVED),
    )
    pay_before = payments.filter(payment_date__lt=date_from).aggregate(
        debit=sum_paise("amount_paise", invoice__direction=RECEIVED),
        credit=sum_paise("amount_paise", invoice__direction=SENT),
    )
    opening = (
        int(inv_before["debit"])
        + int(pay_before["debit"])
        - int(inv_before["credit"])
        - int(pay_before["credit"])
    )

    invoice_rows = (
        invoices.filter(doc_date__gte=date_from, doc_date__lte=date_to)
        .values("id", "doc_date", "invoice_number", "direction", "total_paise", "created_at")
        .order_by("doc_date", "created_at")
    )
    payment_rows = (
        payments.filter(payment_date__gte=date_from, payment_date__lte=date_to)
        .values(
            "id",
            "payment_date",
            "reference",
            "method",
            "amount_paise",
            "created_at",
            "invoice_id",
            "invoice__invoice_number",
            "invoice__direction",
        )
        .order_by("payment_date", "created_at")
    )

    movements = []
    for row in invoice_rows:
        sent = row["direction"] == SENT
        movements.append(
            (
                row["doc_date"],
                0,  # on the same day, invoices come before their payments
                row["created_at"],
                {
                    "date": row["doc_date"].isoformat(),
                    "type": "invoice" if sent else "bill",
                    "reference": row["invoice_number"] or "",
                    "invoice_id": str(row["id"]),
                    "debit_paise": int(row["total_paise"]) if sent else 0,
                    "credit_paise": 0 if sent else int(row["total_paise"]),
                },
            )
        )
    for row in payment_rows:
        received = row["invoice__direction"] == SENT
        number = row["invoice__invoice_number"] or ""
        reference = f"{number} · {row['reference']}" if row["reference"] else number
        movements.append(
            (
                row["payment_date"],
                1,
                row["created_at"],
                {
                    "date": row["payment_date"].isoformat(),
                    "type": "payment_received" if received else "payment_made",
                    "reference": reference,
                    "invoice_id": str(row["invoice_id"]),
                    "debit_paise": 0 if received else int(row["amount_paise"]),
                    "credit_paise": int(row["amount_paise"]) if received else 0,
                },
            )
        )
    movements.sort(key=lambda m: (m[0], m[1], m[2]))

    balance = opening
    entries = []
    for *_, entry in movements:
        balance += entry["debit_paise"] - entry["credit_paise"]
        entries.append({**entry, "balance_paise": balance})

    return {
        "party": {"id": str(party.id), "name": party.display_name, "email": party.email},
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "opening_balance_paise": opening,
        "entries": entries,
        "total_debit_paise": sum(e["debit_paise"] for e in entries),
        "total_credit_paise": sum(e["credit_paise"] for e in entries),
        "closing_balance_paise": balance,
    }


# --- Estimates ------------------------------------------------------------------------------

_ACCEPTED = Q(accepted_at__isnull=False) | Q(converted_invoice__isnull=False)


def _estimates_sent(workspace: Workspace, date_from: date, date_to: date):
    tz = ZoneInfo(workspace.timezone)
    start = datetime.combine(date_from, time.min, tzinfo=tz)
    end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz)
    return Estimate.objects.filter(workspace=workspace, sent_at__gte=start, sent_at__lt=end)


def estimate_conversion(workspace_id, date_from: date, date_to: date) -> dict:
    """Funnel for estimates sent in the period. "Accepted" includes estimates that were
    converted straight to an invoice (conversion implies acceptance)."""
    workspace = resolve_workspace(workspace_id)
    today = workspace_today(workspace)
    qs = _estimates_sent(workspace, date_from, date_to).annotate(
        status=estimate_status_annotation(today)
    )
    stats = qs.aggregate(
        total_sent=Count("id"),
        accepted=Count("id", filter=_ACCEPTED),
        rejected=_count(status="rejected"),
        pending=_count(status="sent"),
        expired=_count(status="expired"),
        converted=_count(converted_invoice__isnull=False),
        avg_accept=Avg(
            ExpressionWrapper(F("accepted_at") - F("sent_at"), output_field=DurationField()),
            filter=Q(accepted_at__isnull=False),
        ),
        value=Coalesce(
            Sum("total_paise", filter=_ACCEPTED & Q(currency=REPORT_CURRENCY)),
            0,
            output_field=BigIntegerField(),
        ),
    )
    return {
        "total_sent": stats["total_sent"],
        "accepted": stats["accepted"],
        "rejected": stats["rejected"],
        "pending": stats["pending"],
        "expired": stats["expired"],
        "converted_to_invoice": stats["converted"],
        "conversion_rate_percent": percent(stats["accepted"], stats["total_sent"]),
        "avg_days_to_accept": _days(stats["avg_accept"]),
        "total_value_paise": int(stats["value"]),
    }


def estimates_sent_list(workspace_id, date_from: date, date_to: date, limit: int = 200) -> list:
    """The estimates behind estimate_conversion(), newest first, with derived status."""
    workspace = resolve_workspace(workspace_id)
    tz = ZoneInfo(workspace.timezone)
    rows = (
        _estimates_sent(workspace, date_from, date_to)
        .annotate(status=estimate_status_annotation(workspace_today(workspace)))
        .order_by("-sent_at")
        .values(
            "id",
            "estimate_number",
            "party__display_name",
            "sent_at",
            "currency",
            "total_paise",
            "status",
        )[:limit]
    )
    return [
        {
            "id": str(row["id"]),
            "estimate_number": row["estimate_number"],
            "party_name": row["party__display_name"] or "",
            "sent_date": row["sent_at"].astimezone(tz).date().isoformat(),
            "currency": row["currency"],
            "total_paise": int(row["total_paise"]),
            "status": row["status"],
        }
        for row in rows
    ]


# --- Dashboard ------------------------------------------------------------------------------


def month_to_date_revenue(workspace_id, today: date) -> dict:
    """Sent-invoice revenue this month so far vs last month up to the same day. Comparing a
    part month with a whole one would show a "drop" at the start of every month."""
    workspace = resolve_workspace(workspace_id)
    month_start = today.replace(day=1)
    year, month = shift_month(today.year, today.month, -1)
    last_start = date(year, month, 1)
    last_same_day = min(last_start + timedelta(days=today.day - 1), _month_end(last_start))
    revenue = report_invoices(workspace, SENT).aggregate(
        this_mtd=sum_paise("total_paise", doc_date__gte=month_start, doc_date__lte=today),
        last_mtd=sum_paise("total_paise", doc_date__gte=last_start, doc_date__lte=last_same_day),
    )
    this_mtd, last_mtd = int(revenue["this_mtd"]), int(revenue["last_mtd"])
    return {
        "this_month_paise": this_mtd,
        "last_month_paise": last_mtd,
        "last_month_to_date": last_same_day.isoformat(),
        "change_percent": change_percent(this_mtd, last_mtd),
    }


def overdue_receivables_paise(workspace_id) -> int:
    """Outstanding on sent invoices past their due date, today."""
    workspace = resolve_workspace(workspace_id)
    return int(
        annotate_status(report_invoices(workspace, SENT), workspace).aggregate(
            total=sum_paise("outstanding_paise", timing_status="overdue")
        )["total"]
    )


def new_customer_count(workspace_id, date_from: date, date_to: date) -> int:
    """Parties whose first-ever sent invoice is dated in the period."""
    workspace = resolve_workspace(workspace_id)
    return (
        report_invoices(workspace, SENT)
        .values("party_id")
        .annotate(first=Min("doc_date"))
        .filter(first__gte=date_from, first__lte=date_to)
        .count()
    )


def dashboard_kpis(workspace_id, period: str | None = DEFAULT_PERIOD) -> dict:
    """Dashboard KPIs. The `revenue_this_month_*`, `*_this_week_*` and `*_30d` keys are fixed
    windows (the AI consultant's brief uses them). The `period_*` keys follow `period`
    (weekly | monthly | yearly | fiscal_year; anything else is monthly): revenue invoiced,
    payments collected, supplier bills due and estimate conversion in the whole period, with
    revenue compared to the previous period of the same kind. Outstanding and overdue are
    always as of today."""
    workspace = resolve_workspace(workspace_id)
    today = workspace_today(workspace)
    period = normalize_period(period)
    p_start, p_end = resolve_period(period, today)
    prev_start, prev_end = previous_period(period, p_start)
    period_label, comparison_label = period_labels(period, p_start)
    month_start = today.replace(day=1)
    year, month = shift_month(today.year, today.month, -1)
    last_start = date(year, month, 1)
    last_end = month_start - timedelta(days=1)
    week_start = today - timedelta(days=today.weekday())  # Monday
    week_end = week_start + timedelta(days=6)

    receivables = annotate_status(report_invoices(workspace, SENT), workspace)
    days_overdue = ExpressionWrapper(
        Value(today, output_field=DateField()) - F("due_date"), output_field=DurationField()
    )
    rec = receivables.aggregate(
        this_month=sum_paise(
            "total_paise", doc_date__gte=month_start, doc_date__lte=_month_end(today)
        ),
        last_month=sum_paise("total_paise", doc_date__gte=last_start, doc_date__lte=last_end),
        period=sum_paise("total_paise", doc_date__gte=p_start, doc_date__lte=p_end),
        previous=sum_paise("total_paise", doc_date__gte=prev_start, doc_date__lte=prev_end),
        outstanding=sum_paise("outstanding_paise"),
        outstanding_count=_count(outstanding_paise__gt=0),
        overdue=sum_paise("outstanding_paise", timing_status="overdue"),
        overdue_count=_count(timing_status="overdue"),
        overdue_avg=Avg(days_overdue, filter=Q(timing_status="overdue")),
    )
    collected = report_payments(workspace).aggregate(
        week=sum_paise(
            "amount_paise",
            invoice__direction=SENT,
            payment_date__gte=week_start,
            payment_date__lte=today,
        ),
        period=sum_paise(
            "amount_paise",
            invoice__direction=SENT,
            payment_date__gte=p_start,
            payment_date__lte=p_end,
        ),
    )
    payables = annotate_status(report_invoices(workspace, RECEIVED), workspace).aggregate(
        week=sum_paise("outstanding_paise", due_date__gte=week_start, due_date__lte=week_end),
        period=sum_paise("outstanding_paise", due_date__gte=p_start, due_date__lte=p_end),
    )
    conversion = estimate_conversion(workspace, today - timedelta(days=30), today)
    period_conversion = estimate_conversion(workspace, p_start, min(p_end, today))

    this_month, last_month = int(rec["this_month"]), int(rec["last_month"])
    period_revenue, previous_revenue = int(rec["period"]), int(rec["previous"])
    return {
        "as_of": today.isoformat(),
        "revenue_this_month_paise": this_month,
        "revenue_last_month_paise": last_month,
        "revenue_change_percent": change_percent(this_month, last_month),
        "outstanding_receivables_paise": int(rec["outstanding"]),
        "outstanding_receivables_count": rec["outstanding_count"],
        "overdue_paise": int(rec["overdue"]),
        "overdue_count": rec["overdue_count"],
        "overdue_avg_days": _days(rec["overdue_avg"]) or 0.0,
        "collected_this_week_paise": int(collected["week"]),
        "payables_due_this_week_paise": int(payables["week"]),
        "estimate_conversion_rate_30d": conversion["conversion_rate_percent"],
        "estimates_sent_30d": conversion["total_sent"],
        "period": period,
        "period_from": p_start.isoformat(),
        "period_to": p_end.isoformat(),
        "period_label": period_label,
        "comparison_label": comparison_label,
        "period_revenue_paise": period_revenue,
        "previous_period_revenue_paise": previous_revenue,
        "period_revenue_change_percent": change_percent(period_revenue, previous_revenue),
        "period_collected_paise": int(collected["period"]),
        "period_payables_due_paise": int(payables["period"]),
        "period_estimate_conversion_rate": period_conversion["conversion_rate_percent"],
        "period_estimates_sent": period_conversion["total_sent"],
    }
