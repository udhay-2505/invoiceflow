"""Online payments via Razorpay (Phase 14): order creation and webhook processing.

Flow: Pay Now (client portal) or Collect payment (in the app) -> we create a Razorpay order
for the invoice's balance -> Razorpay Checkout takes the payment -> two ways in, both ending
in handle_payment_captured():
  * Checkout's success callback: we check its signature, then FETCH the payment from
    Razorpay's API and record it only if Razorpay says it is captured for that order. The
    browser's word is never trusted for money; this makes payments show at once, and works
    where Razorpay can't reach the webhook (localhost).
  * Razorpay's webhook (payment.captured), signature-checked: records it if the callback
    didn't (closed tab, payment captured later).

Idempotency: one Payment per Razorpay payment id (its idempotency_key is a UUID derived
from that id), and an order already marked paid is skipped. Duplicate or retried webhook
events therefore never create a second Payment.
"""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.invoices.models import Invoice
from apps.invoices.services import workspace_today
from apps.payments.models import Payment, RazorpayOrder
from apps.payments.services import paid_total
from apps.workspaces.audit import log_action
from invoiceflow.utils.fields import paise_to_str
from services import razorpay_service

logger = logging.getLogger(__name__)

# Reuse an unpaid order for the same amount instead of creating a new one on every click.
ORDER_REUSE_WINDOW = timedelta(hours=12)
IDEMPOTENCY_NAMESPACE = uuid.UUID("6f1c8b2e-3d4a-5b6c-9e8f-0a1b2c3d4e5f")


class OnlinePaymentError(Exception):
    """An order can't be created; carries the HTTP status and error code for the API."""

    def __init__(self, message: str, code: str, status: int):
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


def payable_online(invoice: Invoice) -> bool:
    """Whether this invoice may offer online payment (feature on, receivable, INR)."""
    return (
        razorpay_service.is_enabled()
        and invoice.is_confirmed
        and not invoice.is_archived
        and invoice.direction == Invoice.Direction.INCOMING
        and invoice.currency == "INR"
        and invoice.total_paise is not None
    )


def _check_payable(invoice: Invoice) -> None:
    if not razorpay_service.is_enabled():
        raise OnlinePaymentError(
            "Online payments are not enabled.", "online_payments_disabled", 503
        )
    if not invoice.is_confirmed or invoice.total_paise is None:
        raise OnlinePaymentError(
            "Only confirmed invoices can be paid online.", "invoice_not_payable", 409
        )
    if invoice.is_archived:
        raise OnlinePaymentError("This invoice is archived.", "invoice_not_payable", 409)
    if invoice.direction != Invoice.Direction.INCOMING:
        raise OnlinePaymentError(
            "Only receivable (incoming) invoices can be paid online.", "invoice_not_payable", 409
        )
    if invoice.currency != "INR":
        raise OnlinePaymentError(
            "Online payment is only available for INR invoices.", "currency_not_supported", 409
        )


def create_order_for(invoice: Invoice) -> RazorpayOrder:
    """A Razorpay order for the invoice's current balance (reusing a recent unpaid one)."""
    _check_payable(invoice)
    with transaction.atomic():
        invoice = Invoice.objects.select_for_update(of=("self",)).get(pk=invoice.pk)
        balance = invoice.total_paise - paid_total(invoice.id)
        if balance <= 0:
            raise OnlinePaymentError("This invoice is already paid.", "invoice_already_paid", 400)
        reusable = (
            RazorpayOrder.objects.filter(
                workspace_id=invoice.workspace_id,
                invoice=invoice,
                status=RazorpayOrder.Status.CREATED,
                amount_paise=balance,
                created_at__gte=timezone.now() - ORDER_REUSE_WINDOW,
            )
            .order_by("-created_at")
            .first()
        )
        if reusable:
            return reusable
        try:
            response = razorpay_service.create_order(balance, receipt=str(invoice.id)[:40])
        except Exception as exc:  # noqa: BLE001 — network/auth/API errors from the SDK
            # Log the error type only: SDK messages can echo request details.
            logger.error(
                "Razorpay order creation failed for invoice %s: %s",
                invoice.id,
                type(exc).__name__,
            )
            raise OnlinePaymentError(
                "Online payment is temporarily unavailable. Please try again later.",
                "payment_gateway_error",
                502,
            ) from exc
        return RazorpayOrder.objects.create(
            workspace_id=invoice.workspace_id,
            invoice=invoice,
            razorpay_order_id=response["id"],
            amount_paise=balance,
            currency="INR",
        )


def order_payload(order: RazorpayOrder) -> dict:
    """What Checkout needs. key_id is the public key; the secret never leaves the server.
    amount_paise is an integer because Razorpay Checkout takes paise; amount is the usual
    decimal string."""
    return {
        "razorpay_order_id": order.razorpay_order_id,
        "amount_paise": order.amount_paise,
        "amount": paise_to_str(order.amount_paise),
        "currency": order.currency,
        "key_id": settings.RAZORPAY_KEY_ID,
    }


def payment_idempotency_key(razorpay_payment_id: str) -> uuid.UUID:
    return uuid.uuid5(IDEMPOTENCY_NAMESPACE, f"razorpay:{razorpay_payment_id}")


def handle_payment_captured(entity: dict) -> str:
    """Record the payment for a verified payment.captured event. Returns what happened
    (for logs/tests): recorded | already_processed | unknown_order | mismatch."""
    order_id = entity.get("order_id") or ""
    payment_id = entity.get("id") or ""
    if not order_id or not payment_id:
        return "unknown_order"
    with transaction.atomic():
        order = (
            RazorpayOrder.objects.select_for_update()
            .select_related("invoice", "workspace")
            .filter(razorpay_order_id=order_id)
            .first()
        )
        if order is None:
            return "unknown_order"
        if order.status == RazorpayOrder.Status.PAID:
            return "already_processed"
        if entity.get("amount") != order.amount_paise or entity.get("currency") != order.currency:
            logger.warning(
                "Razorpay amount/currency mismatch for order %s (payment %s): not recorded",
                order_id,
                payment_id,
            )
            return "mismatch"

        invoice = Invoice.objects.select_for_update(of=("self",)).get(
            pk=order.invoice_id, workspace_id=order.workspace_id
        )
        paid_before = paid_total(invoice.id)
        # The money has been received: record it even if the invoice was paid some other
        # way meanwhile (then it is a confirmed overpayment, visible in the app).
        overpays = paid_before + order.amount_paise > (invoice.total_paise or 0)
        payment, created = Payment.objects.get_or_create(
            idempotency_key=payment_idempotency_key(payment_id),
            defaults={
                "workspace_id": order.workspace_id,
                "invoice": invoice,
                "amount_paise": order.amount_paise,
                "payment_date": workspace_today(order.workspace),
                "method": Payment.Method.ONLINE,
                "reference": payment_id,
                "notes": f"Razorpay payment {payment_id}",
                "is_overpayment_confirmed": overpays,
                "created_by": None,
            },
        )
        order.status = RazorpayOrder.Status.PAID
        order.razorpay_payment_id = payment_id
        order.payment = payment
        order.save(update_fields=["status", "razorpay_payment_id", "payment", "updated_at"])

    if created:
        # IDs and amounts only: never the raw webhook payload.
        log_action(
            None,
            payment,
            "payment_added",
            {
                "invoice_id": invoice.id,
                "amount": paise_to_str(payment.amount_paise),
                "payment_date": payment.payment_date,
                "method": payment.method,
                "source": "razorpay",
                "razorpay_order_id": order_id,
                "razorpay_payment_id": payment_id,
            },
            workspace=order.workspace,
        )
    return "recorded" if created else "already_processed"


def confirm_checkout_payment(
    invoice: Invoice, razorpay_order_id: str, razorpay_payment_id: str, razorpay_signature: str
) -> str:
    """Checkout's success callback for `invoice`.

    Returns invalid (bad signature, or the order isn't this invoice's) | recorded |
    already_processed (the webhook got there first) | pending (not captured yet, or Razorpay
    couldn't be reached: the webhook will record it) | mismatch.
    """
    belongs = RazorpayOrder.objects.filter(
        workspace_id=invoice.workspace_id, invoice=invoice, razorpay_order_id=razorpay_order_id
    ).exists()
    if not belongs or not razorpay_service.verify_signature(
        razorpay_order_id, razorpay_payment_id, razorpay_signature
    ):
        return "invalid"
    try:
        entity = razorpay_service.fetch_payment(razorpay_payment_id)
    except Exception as exc:  # noqa: BLE001 — network/auth/API errors from the SDK
        logger.warning(
            "Razorpay payment fetch failed for %s: %s (left to the webhook)",
            razorpay_payment_id,
            type(exc).__name__,
        )
        return "pending"
    if entity.get("order_id") != razorpay_order_id or entity.get("id") != razorpay_payment_id:
        logger.warning(
            "Razorpay payment %s doesn't belong to order %s", razorpay_payment_id, razorpay_order_id
        )
        return "invalid"
    if entity.get("status") != "captured":
        return "pending"
    return handle_payment_captured(entity)
