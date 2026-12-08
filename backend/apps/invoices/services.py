"""Invoice business logic: derived status, confirmation, duplicate detection, deletion.

Status always comes from utils/status.py: `annotate_status` for querysets (SQL
annotations), `status_for` for a single invoice (pure function). Never inline.
"""

from __future__ import annotations

import logging
from datetime import date

from django.db import transaction
from django.db.models import Count, F, QuerySet, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.documents.models import Document
from apps.extraction.models import ExtractionRecord
from apps.invoices.models import Invoice
from apps.payments.models import Payment
from apps.payments.services import paid_total, paid_total_subquery
from apps.workspaces.models import Workspace
from invoiceflow.utils.exceptions import Conflict
from invoiceflow.utils.fields import paise_to_str
from services.storage import get_storage_backend
from utils.dates import days_between, today_in_tz
from utils.status import InvoiceStatus, derive_status, due_soon_cutoff, status_annotations

logger = logging.getLogger(__name__)


def workspace_today(workspace: Workspace) -> date:
    """'Today' for status purposes, in the workspace's timezone."""
    return today_in_tz(workspace.timezone)


# --- amount paid -------------------------------------------------------------------
# Derived from real Payment rows; the single definition lives in apps/payments/services.


def amount_paid_expression():
    """Pre-aggregated SUM(payments.amount_paise) per invoice, for querysets."""
    return paid_total_subquery()


def amount_paid_for(invoice: Invoice) -> int:
    return paid_total(invoice.pk)


# --- status ------------------------------------------------------------------------


def annotate_status(qs: QuerySet[Invoice], workspace: Workspace) -> QuerySet[Invoice]:
    """Add amount_paid_paise, payment_status, timing_status, display_badge,
    outstanding_paise and overpaid_paise. Intended for confirmed invoices (total set)."""
    today = workspace_today(workspace)
    cutoff = due_soon_cutoff(today, workspace.reminder_window_days)
    return qs.annotate(amount_paid_paise=amount_paid_expression()).annotate(
        **status_annotations(today, cutoff)
    )


def status_for(invoice: Invoice, workspace: Workspace) -> InvoiceStatus | None:
    """Derived status for one invoice, or None while it has no total (pending review)."""
    if not invoice.total_paise or invoice.total_paise <= 0:
        return None
    return derive_status(
        total_paise=invoice.total_paise,
        amount_paid_paise=amount_paid_for(invoice),
        due_date=invoice.due_date,
        today=workspace_today(workspace),
        reminder_window_days=workspace.reminder_window_days,
    )


# --- duplicates --------------------------------------------------------------------


def find_duplicates(invoice: Invoice) -> list:
    """Other confirmed invoices in the workspace with the same number + party + total.

    Invoices without a number are never duplicates.
    """
    if not invoice.invoice_number or invoice.party_id is None or invoice.total_paise is None:
        return []
    return list(
        Invoice.objects.filter(
            workspace_id=invoice.workspace_id,
            review_status=Invoice.ReviewStatus.CONFIRMED,
            invoice_number=invoice.invoice_number,
            party_id=invoice.party_id,
            total_paise=invoice.total_paise,
        )
        .exclude(pk=invoice.pk)
        .values_list("id", flat=True)
    )


# --- confirm -----------------------------------------------------------------------


class ConfirmationError(Exception):
    def __init__(self, fields: dict[str, list[str]]):
        super().__init__("Invoice is not ready to confirm.")
        self.fields = fields


def confirmation_errors(invoice: Invoice) -> dict[str, list[str]]:
    """What's missing or invalid for this invoice to be confirmed (empty dict = ready)."""
    errors: dict[str, list[str]] = {}
    if invoice.direction not in Invoice.Direction.values:
        errors["direction"] = ["Choose whether this invoice is incoming or outgoing."]
    if invoice.party_id is None:
        errors["party_id"] = ["Choose the customer or supplier for this invoice."]
    if invoice.total_paise is None:
        errors["total"] = ["Enter the invoice total."]
    elif invoice.total_paise <= 0:
        errors["total"] = ["The total must be greater than zero."]
    if invoice.invoice_date and invoice.due_date and invoice.due_date < invoice.invoice_date:
        errors["due_date"] = ["Due date can't be before the invoice date."]
    return errors


@transaction.atomic
def confirm_invoice(invoice_id, workspace: Workspace) -> tuple[Invoice, list]:
    """Confirm a pending invoice. Returns (invoice, duplicate_ids); duplicates only warn."""
    invoice = Invoice.objects.select_for_update().get(pk=invoice_id, workspace=workspace)
    if invoice.is_confirmed:
        raise Conflict("This invoice is already confirmed.")
    if invoice.party_id is not None and invoice.party.workspace_id != workspace.id:
        raise Conflict("The selected party belongs to another workspace.")  # defensive
    errors = confirmation_errors(invoice)
    if errors:
        raise ConfirmationError(errors)

    duplicates = find_duplicates(invoice)
    invoice.review_status = Invoice.ReviewStatus.CONFIRMED
    invoice.is_duplicate_flag = bool(duplicates)
    invoice.save(update_fields=["review_status", "is_duplicate_flag", "updated_at"])
    # Record when the user reviewed and saved what the AI extracted (accuracy audits).
    ExtractionRecord.objects.filter(invoice=invoice).update(user_confirmed_at=timezone.now())
    return invoice, duplicates


def refresh_duplicate_flag(invoice: Invoice) -> list:
    """Recompute the warn-only flag after a confirmed invoice is edited."""
    if not invoice.is_confirmed:
        return []
    duplicates = find_duplicates(invoice)
    if invoice.is_duplicate_flag != bool(duplicates):
        invoice.is_duplicate_flag = bool(duplicates)
        invoice.save(update_fields=["is_duplicate_flag", "updated_at"])
    return duplicates


# --- delete ------------------------------------------------------------------------


def delete_stored_files(storage_keys: list[str]) -> None:
    """Remove files after their rows are gone. A failure leaves an orphan file, logged."""
    storage = get_storage_backend()
    for key in storage_keys:
        try:
            storage.delete(key)
        except OSError:
            logger.exception("Could not delete stored file %s", key)


def has_payments(invoice_id) -> bool:
    return Payment.objects.filter(invoice_id=invoice_id).exists()


HAS_PAYMENTS_MESSAGE = "Cannot delete an invoice that has recorded payments. Archive it instead."


def delete_invoice(invoice: Invoice, workspace: Workspace) -> int:
    """Delete an invoice and its documents (rows and files). Returns documents removed.

    pending_review: always deletable. Confirmed (archived or not): only while it has no
    payments; with payments it is a financial record (409, archive it instead). The row
    lock matches the one payment creation takes, so a payment can't slip in between the
    check and the delete.
    """
    with transaction.atomic():
        invoice = Invoice.objects.select_for_update().get(pk=invoice.pk, workspace=workspace)
        if invoice.is_confirmed and has_payments(invoice.pk):
            raise Conflict(HAS_PAYMENTS_MESSAGE)
        documents = Document.objects.select_for_update().filter(invoice=invoice)
        keys = list(documents.values_list("storage_key", flat=True))
        documents.delete()
        invoice.delete()
        # TODO(Phase 8): AuditLog entry ("deleted") once apps.workspaces.AuditLog exists.
    delete_stored_files(keys)
    return len(keys)


# --- archive -----------------------------------------------------------------------


@transaction.atomic
def archive_invoice(invoice: Invoice, workspace: Workspace) -> Invoice:
    """Hide a confirmed invoice from the main list; it stays a full financial record."""
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk, workspace=workspace)
    if not invoice.is_confirmed:
        raise Conflict("Only confirmed invoices can be archived.")
    if invoice.is_archived:
        raise Conflict("Invoice is already archived")
    invoice.is_archived = True
    invoice.save(update_fields=["is_archived", "updated_at"])
    # TODO(Phase 8): AuditLog entry ("archived") once apps.workspaces.AuditLog exists.
    return invoice


@transaction.atomic
def unarchive_invoice(invoice: Invoice, workspace: Workspace) -> Invoice:
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk, workspace=workspace)
    if not invoice.is_archived:
        raise Conflict("Invoice is not archived.")
    invoice.is_archived = False
    invoice.save(update_fields=["is_archived", "updated_at"])
    # TODO(Phase 8): AuditLog entry ("unarchived") once apps.workspaces.AuditLog exists.
    return invoice


# --- per-party activity ------------------------------------------------------------

PARTY_RECENT_INVOICES = 10


def party_activity(party, workspace: Workspace) -> dict:
    """Confirmed-invoice activity for one party, for the party detail page.

    {"invoices": latest 10 (invoice_date DESC), "payment_summary": totals over ALL the
    party's confirmed invoices}. Status comes from status_annotations() via
    annotate_status; amounts are decimal strings. Scoped to the workspace.
    """
    confirmed = Invoice.objects.filter(
        workspace=workspace, party=party, review_status=Invoice.ReviewStatus.CONFIRMED
    )
    annotated = annotate_status(confirmed, workspace)

    recent = annotated.order_by(
        F("invoice_date").desc(nulls_last=True), "-created_at", "id"
    ).values(
        "id",
        "invoice_number",
        "invoice_date",
        "due_date",
        "total_paise",
        "direction",
        "payment_status",
        "timing_status",
        "display_badge",
    )[:PARTY_RECENT_INVOICES]

    totals = annotated.aggregate(
        invoice_count=Count("id"),
        total_outstanding=Coalesce(Sum("outstanding_paise"), 0),
    )
    payments = Payment.objects.filter(workspace=workspace, invoice__in=confirmed).aggregate(
        payment_count=Count("id"), total_paid=Coalesce(Sum("amount_paise"), 0)
    )
    return {
        "invoices": [
            {
                "id": str(row["id"]),
                "invoice_number": row["invoice_number"],
                "invoice_date": row["invoice_date"].isoformat() if row["invoice_date"] else None,
                "due_date": row["due_date"].isoformat() if row["due_date"] else None,
                "total": paise_to_str(row["total_paise"]),
                "direction": row["direction"],
                "payment_status": row["payment_status"],
                "timing_status": row["timing_status"],
                "display_badge": row["display_badge"],
            }
            for row in recent
        ],
        "payment_summary": {
            "total_paid": paise_to_str(int(payments["total_paid"])),
            "total_outstanding": paise_to_str(int(totals["total_outstanding"])),
            "invoice_count": totals["invoice_count"],
            "payment_count": payments["payment_count"],
        },
    }


# --- deadline alerts ---------------------------------------------------------------

ALERT_LIMIT = 20


def deadline_alerts(workspace: Workspace) -> list[dict]:
    """Confirmed, non-archived invoices that are overdue or due soon, most urgent first.

    Classification comes from status_annotations(); a paid invoice has no timing status,
    so it never appears here. Day counts are against the workspace's "today".
    """
    today = workspace_today(workspace)
    rows = (
        annotate_status(
            Invoice.objects.filter(
                workspace=workspace,
                review_status=Invoice.ReviewStatus.CONFIRMED,
                is_archived=False,
            ).select_related("party"),
            workspace,
        )
        .filter(timing_status__in=["overdue", "due_soon"])
        .order_by("due_date", "created_at", "id")[:ALERT_LIMIT]
    )
    alerts = []
    for inv in rows:
        overdue = inv.timing_status == "overdue"
        days = days_between(today, inv.due_date)
        alerts.append(
            {
                "id": str(inv.id),
                "invoice_number": inv.invoice_number,
                "party": (
                    {"id": str(inv.party_id), "display_name": inv.party.display_name}
                    if inv.party_id
                    else None
                ),
                "direction": inv.direction,
                "due_date": inv.due_date.isoformat(),
                "total": paise_to_str(inv.total_paise),
                "outstanding": paise_to_str(inv.outstanding_paise),
                "payment_status": inv.payment_status,
                "timing_status": inv.timing_status,
                "days_overdue": -days if overdue else None,
                "days_until_due": None if overdue else days,
            }
        )
    return alerts
