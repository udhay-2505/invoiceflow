"""Estimates / quotes (Phase 10).

Status is NEVER stored (CLAUDE_REFERENCE.md rule 2): the model records what happened
(sent_at, accepted_at, rejected_at, converted_invoice) and utils/status.py derives
draft / sent / accepted / rejected / expired / converted from it.
Amounts are integer paise, computed server-side from the lines (never from the client).
"""

import uuid

from django.db import models
from django.db.models import Q

from apps.parties.models import Party
from apps.workspaces.models import Workspace


class Estimate(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="estimates")
    party = models.ForeignKey(
        Party, null=True, blank=True, on_delete=models.SET_NULL, related_name="estimates"
    )
    estimate_number = models.CharField(max_length=50)
    estimate_date = models.DateField()
    valid_until = models.DateField(null=True, blank=True)
    currency = models.CharField(max_length=3, default="INR")
    # Sums of the lines' computed amounts (integer paise, never float).
    subtotal_paise = models.BigIntegerField(default=0)
    discount_paise = models.BigIntegerField(default=0)
    tax_amount_paise = models.BigIntegerField(default=0)
    total_paise = models.BigIntegerField(default=0)
    notes = models.TextField(blank=True, default="")
    terms = models.TextField(blank=True, default="")  # payment terms / T&C
    # Lifecycle events; the status is derived from these (utils/status.py).
    sent_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    rejected_at = models.DateTimeField(null=True, blank=True)
    converted_invoice = models.OneToOneField(
        "invoices.Invoice",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="source_estimate",
    )
    # Signed (TimestampSigner) token behind the public portal link; cleared to revoke.
    share_token = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "estimates"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["workspace", "estimate_date"]),
            models.Index(fields=["workspace", "party"]),
            models.Index(fields=["workspace", "estimate_number"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(total_paise__gte=0), name="estimates_total_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(accepted_at__isnull=True) | Q(rejected_at__isnull=True),
                name="estimates_not_both_accepted_and_rejected",
            ),
        ]

    def __str__(self) -> str:
        return self.estimate_number


class EstimateLineItem(models.Model):
    """Same structure and maths as InvoiceLineItem (apps/invoices/line_items.py)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="estimate_line_items"
    )
    estimate = models.ForeignKey(Estimate, on_delete=models.CASCADE, related_name="line_items")
    item = models.ForeignKey(
        "items.Item",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="estimate_lines",
    )
    position = models.PositiveIntegerField(default=0)
    description = models.CharField(max_length=500)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    unit_price_paise = models.BigIntegerField()
    tax_rate_bps = models.IntegerField(default=0)
    discount_bps = models.IntegerField(default=0)
    subtotal_paise = models.BigIntegerField(default=0)
    discount_paise = models.BigIntegerField(default=0)
    tax_amount_paise = models.BigIntegerField(default=0)
    line_total_paise = models.BigIntegerField(default=0)

    class Meta:
        db_table = "estimate_line_items"
        ordering = ["position", "id"]
        indexes = [models.Index(fields=["workspace", "estimate"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="estimate_line_items_quantity_positive"
            ),
            models.CheckConstraint(
                condition=Q(unit_price_paise__gte=0),
                name="estimate_line_items_unit_price_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(tax_rate_bps__gte=0) & Q(tax_rate_bps__lte=10000),
                name="estimate_line_items_tax_rate_range",
            ),
            models.CheckConstraint(
                condition=Q(discount_bps__gte=0) & Q(discount_bps__lte=10000),
                name="estimate_line_items_discount_range",
            ),
        ]

    def __str__(self) -> str:
        return self.description
