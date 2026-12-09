"""Items catalog: reusable products/services for invoice line items."""

import uuid

from django.db import models
from django.db.models import Q

from apps.workspaces.models import Workspace


class Item(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="items")
    name = models.CharField(max_length=255)
    description = models.TextField(blank=True, default="")
    unit_price_paise = models.BigIntegerField(default=0)  # integer paise, never float
    hsn_code = models.CharField(max_length=8, blank=True, default="")  # HSN/SAC, 4-8 digits
    # Basis points: 0 = 0%, 500 = 5%, 1200 = 12%, 1800 = 18%, 2800 = 28%.
    gst_rate_bps = models.IntegerField(default=0)
    unit = models.CharField(max_length=20, default="pcs")  # pcs, kg, hr, ... or free text
    is_active = models.BooleanField(default=True)  # False = soft-deleted
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "items"
        ordering = ["name"]
        indexes = [models.Index(fields=["workspace", "is_active", "name"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(unit_price_paise__gte=0), name="items_unit_price_non_negative"
            ),
            models.CheckConstraint(
                condition=Q(gst_rate_bps__gte=0) & Q(gst_rate_bps__lte=10000),
                name="items_gst_rate_bps_range",
            ),
        ]

    def __str__(self) -> str:
        return self.name
