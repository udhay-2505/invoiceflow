"""Invoice business logic: derived status, confirmation, duplicate detection, deletion.

Status always comes from utils/status.py: `annotate_status` for querysets (SQL
annotations), `status_for` for a single invoice (pure function). Never inline.
"""

from __future__ import annotations

import logging
from datetime import date

from django.db import transaction
from django.db.models import BigIntegerField, QuerySet, Value

from apps.documents.models import Document
from apps.invoices.models import Invoice
from apps.workspaces.models import Workspace
from invoiceflow.utils.exceptions import Conflict
from services.storage import get_storage_backend
from utils.dates import today_in_tz
from utils.status import InvoiceStatus, derive_status, due_soon_cutoff, status_annotations

logger = logging.getLogger(__name__)


def workspace_today(workspace: Workspace) -> date:
    """'Today' for status purposes, in the workspace's timezone."""
    return today_in_tz(workspace.timezone)


# --- amount paid -------------------------------------------------------------------
# Payments arrive in Phase 5. Until then nothing has been paid; these two functions are
# the only places that change when payments exist (Sum of payments.amount_paise).


def amount_paid_expression():
    return Value(0, output_field=BigIntegerField())


def amount_paid_for(invoice: Invoice) -> int:
    return 0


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


def delete_pending_invoice(invoice: Invoice) -> int:
    """Delete a pending-review invoice and its documents (rows and files).

    Confirmed invoices are financial records and can't be deleted (409).
    Returns the number of documents removed.
    """
    if invoice.is_confirmed:
        raise Conflict("Confirmed invoices can't be deleted.")
    with transaction.atomic():
        documents = Document.objects.select_for_update().filter(invoice=invoice)
        keys = list(documents.values_list("storage_key", flat=True))
        documents.delete()
        invoice.delete()
    delete_stored_files(keys)
    return len(keys)
