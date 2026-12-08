"""Streaming CSV exports (Python's csv module + Django's StreamingHttpResponse).

Rows are written one at a time from a server-side cursor (`.iterator()`), so an export of
any size never sits in memory. Amounts are decimal strings, dates YYYY-MM-DD, nulls empty.

Spreadsheet safety: user-entered text that starts with = + - @ (or tab / CR) is prefixed
with an apostrophe so Excel and friends show it as text instead of running it as a formula
(CSV/formula injection). Files start with a UTF-8 BOM so Excel reads ₹ and non-Latin names.
"""

from __future__ import annotations

import csv
from collections.abc import Iterable, Iterator
from datetime import date, datetime
from zoneinfo import ZoneInfo

from django.db.models import F, OuterRef, Q, QuerySet, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.http import StreamingHttpResponse

from apps.invoices.models import Invoice
from apps.payments.models import Payment
from apps.workspaces.models import Workspace
from invoiceflow.utils.fields import paise_to_str

BOM = "﻿"
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

INVOICE_COLUMNS = [
    "Invoice Number",
    "Party",
    "Direction",
    "Invoice Date",
    "Due Date",
    "Currency",
    "Subtotal",
    "Discount",
    "Tax Amount",
    "Total",
    "Amount Paid",
    "Outstanding",
    "Overpaid",
    "Payment Status",
    "Timing Status",
    "Review Status",
    "Archived",
    "Notes",
    "Created At",
]

PAYMENT_COLUMNS = [
    "Payment ID",
    "Invoice Number",
    "Party",
    "Direction",
    "Payment Date",
    "Method",
    "Amount",
    "Reference",
    "Notes",
    "Invoice Total",
    "Invoice Outstanding After Payment",
    "Created At",
]


class Echo:
    """A write-only file-like object: csv.writer writes a row, we hand the string back."""

    def write(self, value: str) -> str:
        return value


def safe_text(value) -> str:
    """User-entered text, neutralised against spreadsheet formula injection."""
    text = "" if value is None else str(value)
    return f"'{text}" if text.startswith(FORMULA_PREFIXES) else text


def iso_date(value: date | None) -> str:
    return value.isoformat() if value else ""


def local_timestamp(value: datetime | None, tz: ZoneInfo) -> str:
    """Timestamps in the workspace's timezone, ISO 8601 with offset (seconds precision)."""
    return value.astimezone(tz).isoformat(timespec="seconds") if value else ""


def money(paise: int | None) -> str:
    return paise_to_str(paise) if paise is not None else ""


def csv_response(rows: Iterable[list[str]], header: list[str], filename: str):
    writer = csv.writer(Echo())

    def stream() -> Iterator[str]:
        yield BOM + writer.writerow(header)
        for row in rows:
            yield writer.writerow(row)

    response = StreamingHttpResponse(stream(), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


# --- invoices ----------------------------------------------------------------------


def invoice_rows(qs: QuerySet[Invoice], workspace: Workspace) -> Iterator[list[str]]:
    """`qs` comes from apps.invoices.filters.filter_invoices (status-annotated)."""
    tz = ZoneInfo(workspace.timezone)
    for inv in qs.select_related("party").iterator(chunk_size=500):
        yield [
            safe_text(inv.invoice_number),
            safe_text(inv.party.display_name if inv.party_id else ""),
            inv.direction,
            iso_date(inv.invoice_date),
            iso_date(inv.due_date),
            inv.currency,
            money(inv.subtotal_paise),
            money(inv.discount_paise),
            money(inv.tax_amount_paise),
            money(inv.total_paise),
            money(inv.amount_paid_paise),
            money(inv.outstanding_paise),
            money(inv.overpaid_paise),
            inv.payment_status or "",
            inv.timing_status or "",  # empty for paid invoices (never overdue)
            inv.review_status,
            "Yes" if inv.is_archived else "No",
            safe_text(inv.description),
            local_timestamp(inv.created_at, tz),
        ]


# --- payments ----------------------------------------------------------------------


def paid_through_this_payment():
    """Cumulative amount paid on the payment's invoice up to and including this payment
    (ordered by payment_date, then created_at, then id), over ALL the invoice's payments,
    not just the exported ones. Correlated subquery, so filters can't distort it."""
    earlier_or_same = Payment.objects.filter(invoice=OuterRef("invoice")).filter(
        Q(payment_date__lt=OuterRef("payment_date"))
        | Q(payment_date=OuterRef("payment_date"), created_at__lt=OuterRef("created_at"))
        | Q(
            payment_date=OuterRef("payment_date"),
            created_at=OuterRef("created_at"),
            id__lte=OuterRef("id"),
        )
    )
    total = earlier_or_same.order_by().values("invoice").annotate(s=Sum("amount_paise")).values("s")
    return Coalesce(Subquery(total), Value(0))


def payments_queryset(
    workspace: Workspace,
    *,
    invoice_id=None,
    direction=None,
    date_from=None,
    date_to=None,
    party_id=None,
) -> QuerySet[Payment]:
    qs = Payment.objects.filter(
        workspace=workspace,
        invoice__workspace=workspace,
        invoice__review_status=Invoice.ReviewStatus.CONFIRMED,
    )
    if invoice_id:
        qs = qs.filter(invoice_id=invoice_id)
    if direction:
        qs = qs.filter(invoice__direction=direction)
    if party_id:
        qs = qs.filter(invoice__party_id=party_id)
    if date_from:
        qs = qs.filter(payment_date__gte=date_from)
    if date_to:
        qs = qs.filter(payment_date__lte=date_to)
    return (
        qs.select_related("invoice__party")
        .annotate(paid_through=paid_through_this_payment())
        .annotate(invoice_total=F("invoice__total_paise"))
        .order_by("payment_date", "created_at", "id")
    )


def payment_rows(qs: QuerySet[Payment], workspace: Workspace) -> Iterator[list[str]]:
    tz = ZoneInfo(workspace.timezone)
    for p in qs.iterator(chunk_size=500):
        invoice = p.invoice
        total = p.invoice_total
        outstanding_after = None if total is None else max(0, total - int(p.paid_through))
        yield [
            str(p.id),
            safe_text(invoice.invoice_number),
            safe_text(invoice.party.display_name if invoice.party_id else ""),
            invoice.direction,
            iso_date(p.payment_date),
            p.get_method_display(),
            money(p.amount_paise),
            safe_text(p.reference),
            safe_text(p.notes),
            money(total),
            money(outstanding_after),
            local_timestamp(p.created_at, tz),
        ]
