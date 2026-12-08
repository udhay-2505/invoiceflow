"""Payment business logic. Balances are always derived from Payment rows, never stored.

Every write locks the invoice row (SELECT ... FOR UPDATE) so the paid total used for
the overpayment check can't change underneath a concurrent request.

Overpayment rule: a change that creates or increases an overpayment needs explicit
confirmation (is_overpayment_confirmed). For a new payment that is exactly "existing
payments + this amount > total". Edits that don't increase the excess (e.g. fixing a
reference on an already-overpaid invoice) don't need re-confirming.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.db.models import BigIntegerField, OuterRef, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from apps.documents.models import Document
from apps.invoices.models import Invoice
from apps.payments.models import Payment
from apps.workspaces.models import Workspace
from invoiceflow.utils.exceptions import Conflict
from invoiceflow.utils.fields import paise_to_str
from services.storage import get_storage_backend

DUPLICATE_PAYMENT = "duplicate_payment"


# --- amount paid / balance ---------------------------------------------------------


def paid_total(invoice_id) -> int:
    """SUM(payments.amount_paise) for one invoice (0 when there are none)."""
    total = Payment.objects.filter(invoice_id=invoice_id).aggregate(s=Sum("amount_paise"))["s"]
    return int(total or 0)


def paid_total_subquery():
    """Per-invoice paid total as a correlated, pre-aggregated subquery for querysets.

    Mirrors DATABASE_SCHEMA.md ("LEFT JOIN (SELECT invoice_id, SUM(amount_paise) ...
    GROUP BY invoice_id)"): aggregating in a subquery never multiplies invoice rows.
    """
    per_invoice = (
        Payment.objects.filter(invoice=OuterRef("pk"), workspace=OuterRef("workspace"))
        .order_by()
        .values("invoice")
        .annotate(s=Sum("amount_paise"))
        .values("s")
    )
    return Coalesce(
        Subquery(per_invoice, output_field=BigIntegerField()),
        Value(0),
        output_field=BigIntegerField(),
    )


def get_invoice_balance(invoice_id) -> dict:
    """{amount_paid_paise, outstanding_paise, overpaid_paise} for an invoice.

    outstanding is floored at 0; overpayment is reported separately. Both are None while
    the invoice has no total (pending review).
    """
    invoice = Invoice.objects.only("id", "total_paise").get(pk=invoice_id)
    paid = paid_total(invoice_id)
    if invoice.total_paise is None:
        return {"amount_paid_paise": paid, "outstanding_paise": None, "overpaid_paise": None}
    return {
        "amount_paid_paise": paid,
        "outstanding_paise": max(0, invoice.total_paise - paid),
        "overpaid_paise": max(0, paid - invoice.total_paise),
    }


def balance_payload(invoice_id) -> dict:
    """The API's balance object: amounts as decimal strings."""
    balance = get_invoice_balance(invoice_id)
    return {
        "amount_paid": paise_to_str(balance["amount_paid_paise"]),
        "outstanding": paise_to_str(balance["outstanding_paise"]),
        "overpaid": paise_to_str(balance["overpaid_paise"]),
    }


# --- guards ------------------------------------------------------------------------


class OverpaymentNeedsConfirmation(Exception):
    def __init__(self, overpaid_by_paise: int):
        super().__init__("This payment exceeds the invoice total.")
        self.overpaid_by_paise = overpaid_by_paise


def ensure_payable(invoice: Invoice) -> None:
    """Payments change only on confirmed, non-archived invoices (otherwise 409).

    Archived invoices are read-only: unarchive first to add, edit or delete a payment.
    """
    if not invoice.is_confirmed:
        raise Conflict("Payments can only be recorded against confirmed invoices.")
    if invoice.is_archived:
        raise Conflict("This invoice is archived. Unarchive it to change its payments.")


def _check_overpayment(total: int, paid_before: int, paid_after: int, confirmed: bool) -> bool:
    """Raise unless allowed; returns True when the result is an (accepted) overpayment
    created or increased by this change."""
    over_before = max(0, paid_before - total)
    over_after = max(0, paid_after - total)
    if over_after > over_before:
        if not confirmed:
            raise OverpaymentNeedsConfirmation(over_after)
        return True
    return False


def _is_duplicate(invoice_id, amount_paise: int, payment_date, exclude_id=None) -> bool:
    """Same invoice + amount + date already recorded (a warning, never a block)."""
    qs = Payment.objects.filter(
        invoice_id=invoice_id, amount_paise=amount_paise, payment_date=payment_date
    )
    if exclude_id is not None:
        qs = qs.exclude(pk=exclude_id)
    return qs.exists()


def _lock_invoice(invoice_id, workspace: Workspace) -> Invoice:
    return Invoice.objects.select_for_update().get(pk=invoice_id, workspace=workspace)


# --- create / update / delete ------------------------------------------------------


@dataclass
class PaymentResult:
    payment: Payment
    created: bool = True
    warning: str | None = None


def _replay(key, invoice_id, workspace: Workspace) -> Payment | None:
    """The payment already stored under this idempotency key, if any.

    A key used for a different invoice or workspace is a client error (409); returning
    that payment would leak another invoice's or workspace's data.
    """
    existing = Payment.objects.filter(idempotency_key=key).first()
    if existing is None:
        return None
    if existing.workspace_id != workspace.id or existing.invoice_id != invoice_id:
        raise Conflict("This idempotency key was already used for a different payment.")
    return existing


@transaction.atomic
def create_payment(*, invoice_id, workspace: Workspace, user, data: dict) -> PaymentResult:
    key = data.get("idempotency_key") or uuid.uuid4()
    existing = _replay(key, invoice_id, workspace)
    if existing is not None:
        return PaymentResult(payment=existing, created=False)

    invoice = _lock_invoice(invoice_id, workspace)
    ensure_payable(invoice)
    existing = _replay(key, invoice_id, workspace)  # re-check under the lock
    if existing is not None:
        return PaymentResult(payment=existing, created=False)

    amount = data["amount"]
    paid_before = paid_total(invoice.id)
    overpays = _check_overpayment(
        invoice.total_paise,
        paid_before,
        paid_before + amount,
        bool(data.get("is_overpayment_confirmed")),
    )
    duplicate = _is_duplicate(invoice.id, amount, data["payment_date"])
    try:
        with transaction.atomic():
            payment = Payment.objects.create(
                workspace=workspace,
                invoice=invoice,
                amount_paise=amount,
                payment_date=data["payment_date"],
                method=data["method"],
                reference=data.get("reference", ""),
                notes=data.get("notes", ""),
                idempotency_key=key,
                is_overpayment_confirmed=overpays,
                created_by=user,
            )
    except IntegrityError:
        # Lost a race with an identical submission: return that one instead.
        existing = _replay(key, invoice_id, workspace)
        if existing is None:
            raise
        return PaymentResult(payment=existing, created=False)
    return PaymentResult(payment=payment, warning=DUPLICATE_PAYMENT if duplicate else None)


UPDATABLE_FIELDS = ("payment_date", "method", "reference", "notes")


@transaction.atomic
def update_payment(*, payment: Payment, workspace: Workspace, data: dict) -> PaymentResult:
    """Edit amount/date/method/reference/notes. The idempotency key never changes."""
    invoice = _lock_invoice(payment.invoice_id, workspace)
    ensure_payable(invoice)
    payment = Payment.objects.select_for_update().get(pk=payment.pk)

    new_amount = data.get("amount", payment.amount_paise)
    paid_before = paid_total(invoice.id)
    paid_after = paid_before - payment.amount_paise + new_amount
    increases = _check_overpayment(
        invoice.total_paise,
        paid_before,
        paid_after,
        bool(data.get("is_overpayment_confirmed")),
    )
    if increases:
        payment.is_overpayment_confirmed = True
    elif paid_after <= invoice.total_paise:
        payment.is_overpayment_confirmed = False  # no longer an overpayment

    payment.amount_paise = new_amount
    for field in UPDATABLE_FIELDS:
        if field in data:
            setattr(payment, field, data[field])
    payment.save()
    duplicate = _is_duplicate(
        invoice.id, payment.amount_paise, payment.payment_date, exclude_id=payment.pk
    )
    return PaymentResult(payment=payment, warning=DUPLICATE_PAYMENT if duplicate else None)


def delete_payment(*, payment: Payment, workspace: Workspace) -> str:
    """Hard-delete a payment. Receipt-only documents go with it (rows and files);
    documents also linked to an invoice are just unlinked. Returns the invoice id."""
    with transaction.atomic():
        ensure_payable(_lock_invoice(payment.invoice_id, workspace))
        receipts = Document.objects.filter(payment=payment, invoice__isnull=True)
        keys = list(receipts.values_list("storage_key", flat=True))
        receipts.delete()
        invoice_id = str(payment.invoice_id)
        payment.delete()  # remaining linked documents: payment_id -> NULL
    storage = get_storage_backend()
    for key in keys:
        try:
            storage.delete(key)
        except OSError:
            pass  # orphan file; the row is already gone
    return invoice_id
