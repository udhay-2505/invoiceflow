"""Invoices. Amounts are integer paise; status is never stored (see utils/status.py)."""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.parties.models import Party
from apps.workspaces.models import Workspace


class Invoice(models.Model):
    class Direction(models.TextChoices):
        INCOMING = "incoming", "Incoming (receivable)"
        OUTGOING = "outgoing", "Outgoing (payable)"

    class ReviewStatus(models.TextChoices):
        PENDING_REVIEW = "pending_review", "Pending review"
        CONFIRMED = "confirmed", "Confirmed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="invoices")
    # Set during review; required to confirm. RESTRICT: a party with invoices can't be
    # deleted on its own (archive it instead), but deleting the whole workspace still
    # cascades. PROTECT would block that cascade too.
    party = models.ForeignKey(
        Party, on_delete=models.RESTRICT, null=True, blank=True, related_name="invoices"
    )
    direction = models.CharField(max_length=10, choices=Direction.choices)
    # NULL when the document has no readable number; never flagged as a duplicate.
    invoice_number = models.CharField(max_length=100, null=True, blank=True)  # noqa: DJ001
    invoice_date = models.DateField(null=True, blank=True)
    due_date = models.DateField(null=True, blank=True)
    currency = models.CharField(max_length=3, default="INR")
    description = models.TextField(blank=True)
    subtotal_paise = models.BigIntegerField(null=True, blank=True)
    discount_paise = models.BigIntegerField(default=0)
    tax_amount_paise = models.BigIntegerField(default=0)
    # NULL while pending review (nothing extracted yet); required and > 0 to confirm.
    total_paise = models.BigIntegerField(null=True, blank=True)
    review_status = models.CharField(
        max_length=20, choices=ReviewStatus.choices, default=ReviewStatus.PENDING_REVIEW
    )
    is_duplicate_flag = models.BooleanField(default=False)
    # Hidden from the main list but kept as a financial record. Confirmed invoices only.
    is_archived = models.BooleanField(default=False)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="invoices_created"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "invoices"
        indexes = [
            models.Index(fields=["workspace", "direction"]),
            models.Index(fields=["workspace", "party"]),
            models.Index(fields=["workspace", "due_date"]),
            models.Index(fields=["workspace", "review_status"]),
            models.Index(fields=["workspace", "is_archived"]),
            models.Index(
                fields=["workspace", "invoice_number"],
                condition=Q(invoice_number__isnull=False),
                name="invoices_ws_number_partial_idx",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(direction__in=["incoming", "outgoing"]),
                name="invoice_direction_valid",
            ),
            models.CheckConstraint(
                condition=Q(review_status__in=["pending_review", "confirmed"]),
                name="invoice_review_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(subtotal_paise__isnull=True) | Q(subtotal_paise__gte=0),
                name="invoice_subtotal_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(discount_paise__gte=0), name="invoice_discount_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(tax_amount_paise__gte=0), name="invoice_tax_non_negative"
            ),
            # A total may be missing while pending review, but is never zero or negative.
            models.CheckConstraint(
                condition=Q(total_paise__isnull=True) | Q(total_paise__gt=0),
                name="invoice_total_positive",
            ),
            # Safety net for the confirm step: a confirmed invoice always has a party and total.
            models.CheckConstraint(
                condition=~Q(review_status="confirmed")
                | (Q(total_paise__isnull=False) & Q(party__isnull=False)),
                name="invoice_confirmed_has_party_and_total",
            ),
        ]

    def __str__(self) -> str:
        return self.invoice_number or f"Invoice {self.id}"

    @property
    def is_confirmed(self) -> bool:
        return self.review_status == self.ReviewStatus.CONFIRMED
