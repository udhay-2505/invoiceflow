"""The one and only payment/timing status engine (ARCHITECTURE.md section 7).

Status is never stored. Single invoices use `derive_status`; querysets use
`status_annotations`. Both encode the same rules and are tested against each other:

payment_status:
    paid >= total -> "paid"
    paid > 0      -> "partially_paid"
    else          -> "unpaid"

timing_status (None when paid):
    no due date               -> "no_due_date"
    today > due_date          -> "overdue"
    due_date <= due_soon_cutoff -> "due_soon"   (cutoff = today + reminder window)
    else                      -> "not_due"

display_badge precedence: paid > overdue > partially_paid > unpaid
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Literal

from django.db.models import Case, CharField, F, Q, Value, When
from django.db.models.functions import Greatest

from utils.dates import days_between

PaymentStatus = Literal["unpaid", "partially_paid", "paid"]
TimingStatus = Literal["no_due_date", "overdue", "due_soon", "not_due"]
DisplayBadge = Literal["paid", "overdue", "partially_paid", "unpaid"]


@dataclass(frozen=True)
class InvoiceStatus:
    payment_status: PaymentStatus
    timing_status: TimingStatus | None  # None when paid
    display_badge: DisplayBadge
    amount_paid_paise: int
    outstanding_paise: int  # floored at 0
    overpaid_paise: int  # 0 unless payments exceed the total
    days_until_due: int | None  # set for due_soon / not_due ("Due in N days")
    days_overdue: int | None  # set for overdue ("Overdue by N days")


def due_soon_cutoff(today: date, reminder_window_days: int) -> date:
    return today + timedelta(days=reminder_window_days)


def derive_status(
    total_paise: int,
    amount_paid_paise: int,
    due_date: date | None,
    today: date,
    reminder_window_days: int,
) -> InvoiceStatus:
    """Derive the status of one invoice. `today` must already be in the workspace timezone."""
    if total_paise <= 0:
        raise ValueError("total_paise must be positive.")
    if amount_paid_paise < 0:
        raise ValueError("amount_paid_paise cannot be negative.")
    if reminder_window_days < 0:
        raise ValueError("reminder_window_days cannot be negative.")

    outstanding = max(0, total_paise - amount_paid_paise)
    overpaid = max(0, amount_paid_paise - total_paise)

    payment_status: PaymentStatus
    if amount_paid_paise >= total_paise:
        payment_status = "paid"
    elif amount_paid_paise > 0:
        payment_status = "partially_paid"
    else:
        payment_status = "unpaid"

    timing_status: TimingStatus | None = None
    days_until_due: int | None = None
    days_overdue: int | None = None
    if payment_status != "paid":
        if due_date is None:
            timing_status = "no_due_date"
        elif today > due_date:
            timing_status = "overdue"
            days_overdue = days_between(due_date, today)
        else:
            days_until_due = days_between(today, due_date)
            if due_date <= due_soon_cutoff(today, reminder_window_days):
                timing_status = "due_soon"
            else:
                timing_status = "not_due"

    display_badge: DisplayBadge
    if payment_status == "paid":
        display_badge = "paid"
    elif timing_status == "overdue":
        display_badge = "overdue"
    else:
        display_badge = payment_status

    return InvoiceStatus(
        payment_status=payment_status,
        timing_status=timing_status,
        display_badge=display_badge,
        amount_paid_paise=amount_paid_paise,
        outstanding_paise=outstanding,
        overpaid_paise=overpaid,
        days_until_due=days_until_due,
        days_overdue=days_overdue,
    )


def status_annotations(today: date, due_soon_cutoff: date) -> dict:
    """ORM annotations computing the same status in SQL, for lists, dashboard and exports.

    The queryset must already expose `total_paise`, `due_date` and an
    `amount_paid_paise` annotation coalesced to 0. Use the pre-aggregated subquery from
    DATABASE_SCHEMA.md (a per-invoice SUM in a subquery, never a join that multiplies
    invoice rows), as apps.payments.services.paid_total_subquery() does:

        qs.annotate(amount_paid_paise=paid_total_subquery())
          .annotate(**status_annotations(today, cutoff))

    Pass `today` and `due_soon_cutoff` already computed in the workspace timezone.
    """
    is_paid = Q(amount_paid_paise__gte=F("total_paise"))
    is_overdue = Q(due_date__lt=today)

    payment_status = Case(
        When(is_paid, then=Value("paid")),
        When(amount_paid_paise__gt=0, then=Value("partially_paid")),
        default=Value("unpaid"),
        output_field=CharField(),
    )
    timing_status = Case(
        When(is_paid, then=Value(None, output_field=CharField())),
        When(due_date__isnull=True, then=Value("no_due_date")),
        When(is_overdue, then=Value("overdue")),
        When(due_date__lte=due_soon_cutoff, then=Value("due_soon")),
        default=Value("not_due"),
        output_field=CharField(),
    )
    display_badge = Case(
        When(is_paid, then=Value("paid")),
        When(is_overdue, then=Value("overdue")),
        When(amount_paid_paise__gt=0, then=Value("partially_paid")),
        default=Value("unpaid"),
        output_field=CharField(),
    )
    return {
        "payment_status": payment_status,
        "timing_status": timing_status,
        "display_badge": display_badge,
        "outstanding_paise": Greatest(Value(0), F("total_paise") - F("amount_paid_paise")),
        "overpaid_paise": Greatest(Value(0), F("amount_paid_paise") - F("total_paise")),
    }


# --- Estimates (Phase 10) -------------------------------------------------------------
#
# Estimate status is derived, like invoice status: the model stores what happened
# (sent_at, accepted_at, rejected_at, converted_invoice) and the status is computed here.
# Precedence: converted > accepted > rejected > expired > sent > draft.
#   expired  = valid_until is before today (workspace timezone) and the estimate isn't
#              accepted, rejected or converted.

EstimateStatus = Literal["draft", "sent", "accepted", "rejected", "expired", "converted"]
ESTIMATE_STATUSES: tuple[str, ...] = (
    "draft",
    "sent",
    "accepted",
    "rejected",
    "expired",
    "converted",
)


def derive_estimate_status(
    *,
    sent_at,
    accepted_at,
    rejected_at,
    converted_invoice_id,
    valid_until: date | None,
    today: date,
) -> EstimateStatus:
    if converted_invoice_id is not None:
        return "converted"
    if accepted_at is not None:
        return "accepted"
    if rejected_at is not None:
        return "rejected"
    if valid_until is not None and valid_until < today:
        return "expired"
    if sent_at is not None:
        return "sent"
    return "draft"


def estimate_status_annotation(today: date) -> Case:
    """The same derivation as an ORM expression (for list filters): annotate as `status`."""
    return Case(
        When(converted_invoice__isnull=False, then=Value("converted")),
        When(accepted_at__isnull=False, then=Value("accepted")),
        When(rejected_at__isnull=False, then=Value("rejected")),
        When(valid_until__lt=today, then=Value("expired")),
        When(sent_at__isnull=False, then=Value("sent")),
        default=Value("draft"),
        output_field=CharField(),
    )
