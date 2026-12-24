"""Recurring invoices: schedule maths, derived status, lines, and invoice generation.

Occurrence k of a schedule is start_date + k periods (weekly = 7 days, monthly = 1 month,
quarterly = 3 months, yearly = 12 months), always counted from start_date. A date past the
end of a shorter month is clamped to its last day (31 Jan -> 28/29 Feb -> 31 Mar), so a
schedule never drifts. next_date is always one of these occurrences.

Status is derived, never stored:
    paused  is_active is False
    ended   end_date is set and the next occurrence falls after it
    active  otherwise
"""

from __future__ import annotations

import calendar
import logging
from dataclasses import dataclass
from datetime import date, timedelta

from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q

from apps.documents.models import Document
from apps.invoices import line_items as line_math
from apps.invoices.models import Invoice, RecurringInvoice, RecurringInvoiceLineItem
from apps.invoices.numbering import generate_invoice_number
from apps.invoices.services import workspace_today
from invoiceflow.utils.fields import paise_to_str

logger = logging.getLogger(__name__)

Frequency = RecurringInvoice.Frequency
MONTHS_PER_PERIOD = {Frequency.MONTHLY: 1, Frequency.QUARTERLY: 3, Frequency.YEARLY: 12}
# A schedule that missed many runs (the job was down, or the server clock jumped) catches
# up at most this many occurrences per run; the rest follow on later runs.
MAX_CATCH_UP = 12


# --- schedule maths -----------------------------------------------------------------


def add_months(day: date, months: int) -> date:
    """`day` moved by `months`, clamped to the last day of the target month."""
    index = day.month - 1 + months
    year, month = day.year + index // 12, index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def occurrence(start: date, frequency: str, k: int) -> date:
    """The k-th occurrence (k = 0 is start itself)."""
    if frequency == Frequency.WEEKLY:
        return start + timedelta(weeks=k)
    return add_months(start, MONTHS_PER_PERIOD[frequency] * k)


def first_occurrence_on_or_after(start: date, frequency: str, day: date) -> date:
    """The earliest occurrence that is >= day (start itself if day <= start)."""
    if day <= start:
        return start
    if frequency == Frequency.WEEKLY:
        k = -(-(day - start).days // 7)  # ceiling division
    else:
        months = (day.year - start.year) * 12 + day.month - start.month
        k = max(0, months // MONTHS_PER_PERIOD[frequency])
    while occurrence(start, frequency, k) < day:
        k += 1
    return occurrence(start, frequency, k)


def next_occurrence_after(start: date, frequency: str, day: date) -> date:
    """The earliest occurrence strictly after day."""
    return first_occurrence_on_or_after(start, frequency, day + timedelta(days=1))


def status_of(recurring: RecurringInvoice) -> str:
    if not recurring.is_active:
        return "paused"
    if recurring.end_date is not None and recurring.next_date > recurring.end_date:
        return "ended"
    return "active"


# --- lines --------------------------------------------------------------------------


def replace_lines(recurring: RecurringInvoice, lines: list[dict]) -> None:
    """Replace the schedule's lines with `lines` (validated LineItemInputSerializer dicts).
    A missing tax_type is taken from the GSTINs (apps/invoices/gst.py)."""
    from apps.invoices.gst import suggested_tax_type

    default_type = suggested_tax_type(recurring.workspace, recurring.party)
    RecurringInvoiceLineItem.objects.filter(recurring_invoice=recurring).delete()
    RecurringInvoiceLineItem.objects.bulk_create(
        RecurringInvoiceLineItem(
            workspace_id=recurring.workspace_id,
            recurring_invoice=recurring,
            item=line["item"],
            position=position,
            description=line["description"],
            quantity=line["quantity"],
            unit_price_paise=line["unit_price_paise"],
            tax_rate_bps=line["tax_rate_bps"],
            discount_bps=line["discount_bps"],
            hsn_sac_code=line.get("hsn_sac_code", ""),
            tax_type=line.get("tax_type") or default_type,
        )
        for position, line in enumerate(lines)
    )


def stored_lines(recurring: RecurringInvoice) -> list[dict]:
    """The schedule's lines as replace_line_items() input."""
    return [
        {
            "item": line.item,
            "description": line.description,
            "quantity": line.quantity,
            "unit_price_paise": line.unit_price_paise,
            "tax_rate_bps": line.tax_rate_bps,
            "discount_bps": line.discount_bps,
            "hsn_sac_code": line.hsn_sac_code,
            "tax_type": line.tax_type,
        }
        for line in recurring.line_items.select_related("item")
    ]


def _computed(line: RecurringInvoiceLineItem) -> line_math.LineAmounts:
    return line_math.compute_line(
        line.unit_price_paise, line.quantity, line.tax_rate_bps, line.discount_bps
    )


# --- API shapes ---------------------------------------------------------------------


def line_payload(line: RecurringInvoiceLineItem) -> dict:
    """Same shape as an invoice line; the amounts are what each generated invoice gets."""
    amounts = _computed(line)
    return {
        "id": str(line.id),
        "item_id": str(line.item_id) if line.item_id else None,
        "description": line.description,
        "quantity": str(line.quantity),
        "unit_price": paise_to_str(line.unit_price_paise),
        "tax_rate_bps": line.tax_rate_bps,
        "discount_bps": line.discount_bps,
        "hsn_sac_code": line.hsn_sac_code,
        "tax_type": line.tax_type,
        "subtotal": paise_to_str(amounts.subtotal_paise),
        "discount": paise_to_str(amounts.discount_paise),
        "tax_amount": paise_to_str(amounts.tax_amount_paise),
        **line_math.gst_payload(
            line_math.split_tax(amounts.tax_amount_paise, line.tax_rate_bps, line.tax_type)
        ),
        "line_total": paise_to_str(amounts.line_total_paise),
    }


def payload(recurring: RecurringInvoice, *, include_lines: bool = True) -> dict:
    lines = list(recurring.line_items.all())  # prefetched by the views
    totals = line_math.sum_lines([_computed(line) for line in lines])
    party = recurring.party
    data = {
        "id": str(recurring.id),
        "party": {"id": str(party.id), "display_name": party.display_name, "email": party.email},
        "direction": recurring.direction,
        "frequency": recurring.frequency,
        "start_date": recurring.start_date.isoformat(),
        "end_date": recurring.end_date.isoformat() if recurring.end_date else None,
        "next_date": recurring.next_date.isoformat(),
        "is_active": recurring.is_active,
        "status": status_of(recurring),
        "description": recurring.description,
        "currency": recurring.currency,
        "subtotal": paise_to_str(totals.subtotal_paise),
        "discount": paise_to_str(totals.discount_paise),
        "tax_amount": paise_to_str(totals.tax_amount_paise),
        "total": paise_to_str(totals.total_paise),
        "created_at": recurring.created_at.isoformat(),
        "updated_at": recurring.updated_at.isoformat(),
    }
    if include_lines:
        data["line_items"] = [line_payload(line) for line in lines]
    return data


def audit_snapshot(recurring: RecurringInvoice) -> dict:
    return {
        "party_id": recurring.party_id,
        "direction": recurring.direction,
        "frequency": recurring.frequency,
        "start_date": recurring.start_date,
        "end_date": recurring.end_date,
        "next_date": recurring.next_date,
        "is_active": recurring.is_active,
        "description": recurring.description,
        "currency": recurring.currency,
    }


# --- generation ---------------------------------------------------------------------


@dataclass(frozen=True)
class Generated:
    invoice: Invoice
    occurrence: date


def due_schedules(today: date):
    """Active schedules with an occurrence on or before `today` that isn't past end_date.

    `today` is only a coarse prefilter (the latest timezone); each schedule is re-checked
    against its own workspace's today by generate_one().
    """
    return RecurringInvoice.objects.filter(is_active=True, next_date__lte=today).filter(
        Q(end_date__isnull=True) | Q(end_date__gte=F("next_date"))
    )


def due_occurrences(recurring: RecurringInvoice, today: date) -> list[date]:
    """Occurrences from next_date up to today (and end_date), at most MAX_CATCH_UP."""
    if not recurring.is_active:
        return []
    last = today if recurring.end_date is None else min(today, recurring.end_date)
    dates, when = [], recurring.next_date
    while when <= last and len(dates) < MAX_CATCH_UP:
        dates.append(when)
        when = next_occurrence_after(recurring.start_date, recurring.frequency, when)
    return dates


def generate_one(recurring_id) -> Generated | None:
    """Generate the invoice for the next due occurrence and advance next_date.

    Runs in its own transaction under the schedule's row lock and re-checks that the
    occurrence is still due, so overlapping runs never generate the same occurrence twice.
    Returns None when nothing is due (any more).
    """
    with transaction.atomic():
        recurring = (
            RecurringInvoice.objects.select_for_update(of=("self",))
            .select_related("workspace", "party", "created_by")
            .filter(pk=recurring_id)
            .first()
        )
        if recurring is None or not recurring.is_active:
            return None
        today = workspace_today(recurring.workspace)
        when = recurring.next_date
        if when > today or (recurring.end_date is not None and when > recurring.end_date):
            return None
        lines = stored_lines(recurring)
        if not lines:
            logger.warning("Recurring invoice %s has no line items; skipped.", recurring.pk)
            return None

        workspace = recurring.workspace
        invoice = Invoice.objects.create(
            workspace=workspace,
            party=recurring.party,
            direction=recurring.direction,
            invoice_number=generate_invoice_number(workspace, recurring.direction),
            invoice_date=when,
            due_date=when + timedelta(days=recurring.payment_terms_days),
            currency=recurring.currency,
            description=recurring.description,
            review_status=Invoice.ReviewStatus.PENDING_REVIEW,
            created_by=recurring.created_by,
            recurring_invoice=recurring,
        )
        # Same server-side maths as every other line-item invoice; sets the totals.
        line_math.replace_line_items(invoice, lines)
        recurring.next_date = next_occurrence_after(recurring.start_date, recurring.frequency, when)
        recurring.save(update_fields=["next_date", "updated_at"])
    return Generated(invoice, when)


def pending_generated_invoices(workspace):
    """Invoices waiting for review that weren't uploaded: the ones schedules generated.

    Matched by "no document" rather than by the schedule link, so they stay listed even
    if their schedule is deleted (the link is then cleared).
    """
    return (
        Invoice.objects.filter(
            workspace=workspace, review_status=Invoice.ReviewStatus.PENDING_REVIEW
        )
        .exclude(Exists(Document.objects.filter(invoice=OuterRef("pk"))))
        .select_related("party", "recurring_invoice")
        .order_by("invoice_date", "created_at", "id")
    )


def resume_date(recurring: RecurringInvoice) -> date:
    """next_date for a schedule being (re)started today: the first occurrence from today on,
    so the occurrences missed while paused (or before it was created) aren't generated."""
    today = workspace_today(recurring.workspace)
    return first_occurrence_on_or_after(recurring.start_date, recurring.frequency, today)
