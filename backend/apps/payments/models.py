"""Payments against confirmed invoices. Balances are always derived, never stored."""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.invoices.models import Invoice
from apps.workspaces.models import Workspace


class Payment(models.Model):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        UPI = "upi", "UPI"
        BANK_TRANSFER = "bank_transfer", "Bank transfer"
        CARD = "card", "Card"
        CHEQUE = "cheque", "Cheque"
        OTHER = "other", "Other"
        ONLINE = "online", "Online (Razorpay)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Denormalised from invoice.workspace for workspace-scoped queries (always equal).
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="payments")
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="payments")
    amount_paise = models.BigIntegerField()
    payment_date = models.DateField()
    method = models.CharField(max_length=30, choices=Method.choices)
    reference = models.CharField(max_length=255, blank=True)  # transaction ref / UTR
    notes = models.TextField(blank=True)
    # Client-generated per submission; a resubmit with the same key returns the original.
    idempotency_key = models.UUIDField(unique=True, default=uuid.uuid4)
    # The user explicitly acknowledged that this payment overpays the invoice.
    is_overpayment_confirmed = models.BooleanField(default=False)
    # Null for payments recorded automatically (Razorpay webhook), not by a user.
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="payments_created",
        null=True,
        blank=True,
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "payments"
        ordering = ["-payment_date", "-created_at"]
        indexes = [
            models.Index(fields=["invoice"]),
            models.Index(fields=["workspace", "payment_date"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount_paise__gt=0), name="payment_amount_positive"),
            models.CheckConstraint(
                condition=Q(
                    method__in=["cash", "upi", "bank_transfer", "card", "cheque", "other", "online"]
                ),
                name="payment_method_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"Payment {self.amount_paise} paise on {self.payment_date}"


class RazorpayOrder(models.Model):
    """A Razorpay order created for paying (the balance of) one invoice online.

    Status is the gateway's state of this order, not the invoice's payment status (that is
    always derived from Payment rows). A Payment is linked only after the webhook's
    signature has been verified.
    """

    class Status(models.TextChoices):
        CREATED = "created", "Created"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="razorpay_orders"
    )
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="razorpay_orders")
    razorpay_order_id = models.CharField(max_length=100, unique=True)
    amount_paise = models.BigIntegerField()
    currency = models.CharField(max_length=10, default="INR")
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.CREATED)
    # Filled in by the webhook once the payment is captured.
    razorpay_payment_id = models.CharField(max_length=100, blank=True)
    payment = models.ForeignKey(
        Payment, null=True, blank=True, on_delete=models.SET_NULL, related_name="razorpay_orders"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "razorpay_orders"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["workspace", "invoice"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_paise__gt=0), name="razorpay_order_amount_positive"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["created", "paid", "failed"]),
                name="razorpay_order_status_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.razorpay_order_id} ({self.status})"
