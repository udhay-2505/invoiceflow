"""Workspace: the business that owns all data; and its immutable audit log."""

import uuid

from django.conf import settings
from django.db import models


class Workspace(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=255)
    legal_name = models.CharField(max_length=255, blank=True)
    gstin = models.CharField(max_length=15, blank=True)
    pan = models.CharField(max_length=10, blank=True, default="")
    # Branding (Phase 11): storage key of the logo (via StorageBackend; not a FileField).
    logo = models.CharField(max_length=500, blank=True, default="")
    # Company identity / address (Phase 11; replaces the earlier single `address` text).
    address_line1 = models.CharField(max_length=255, blank=True, default="")
    address_line2 = models.CharField(max_length=255, blank=True, default="")
    city = models.CharField(max_length=100, blank=True, default="")
    state = models.CharField(max_length=100, blank=True, default="")
    pincode = models.CharField(max_length=10, blank=True, default="")
    country = models.CharField(max_length=100, blank=True, default="IN")
    website = models.CharField(max_length=255, blank=True, default="")
    phone = models.CharField(max_length=20, blank=True, default="")
    email = models.CharField(max_length=255, blank=True, default="")
    # Invoice defaults. (Renamed from base_currency in Phase 11.)
    default_currency = models.CharField(max_length=3, default="INR")
    default_payment_terms_days = models.IntegerField(null=True, blank=True)  # null = none
    default_tax_rate_bps = models.IntegerField(default=1800)  # mirrors the default tax rate
    timezone = models.CharField(max_length=100, default="Asia/Kolkata")
    reminder_window_days = models.IntegerField(default=7)
    # Invoice numbering (Phase 9): incoming invoices use invoice_prefix + next_invoice_number,
    # outgoing bills use bill_prefix + next_bill_number. Advanced under a row lock.
    invoice_prefix = models.CharField(max_length=10, default="INV-")
    bill_prefix = models.CharField(max_length=10, default="BILL-")
    next_invoice_number = models.PositiveIntegerField(default=1)
    next_bill_number = models.PositiveIntegerField(default=1)
    # Estimate numbering (Phase 10): est_prefix + next_estimate_number ("EST-0001").
    est_prefix = models.CharField(max_length=10, default="EST-")
    next_estimate_number = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "workspaces"
        constraints = [
            models.CheckConstraint(
                condition=models.Q(reminder_window_days__gt=0),
                name="workspace_reminder_window_days_gt_0",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def address_lines(self) -> list[str]:
        """The postal address as display lines (empty parts left out)."""
        city_line = ", ".join(part for part in (self.city, self.state) if part)
        if self.pincode:
            city_line = f"{city_line} {self.pincode}".strip()
        lines = [
            line for line in (self.address_line1, self.address_line2, city_line) if line.strip()
        ]
        if not lines:
            return []  # the country alone (it defaults to IN) isn't an address
        country = "India" if self.country.strip().upper() in ("IN", "INDIA") else self.country
        return [*lines, country] if country.strip() else lines

    @property
    def full_address(self) -> str:
        return "\n".join(self.address_lines)


class WorkspaceTaxRate(models.Model):
    """A tax rate offered on line items (Phase 11). Exactly one active default per workspace,
    kept in sync with Workspace.default_tax_rate_bps."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="tax_rates")
    name = models.CharField(max_length=50)  # e.g. "GST 18%", "IGST 12%", "Zero Rated"
    rate_bps = models.IntegerField()  # basis points: 1800 = 18%
    is_default = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)  # False = soft-deleted
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "workspace_tax_rates"
        ordering = ["rate_bps", "name"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(rate_bps__gte=0) & models.Q(rate_bps__lte=10000),
                name="workspace_tax_rates_rate_range",
            ),
            models.UniqueConstraint(
                fields=["workspace"],
                condition=models.Q(is_default=True),
                name="workspace_tax_rates_one_default",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class AuditLog(models.Model):
    """Immutable record of a key action. Rows are never updated or deleted by the app:
    save() refuses to change an existing row and delete() refuses outright. (Deleting a
    whole workspace still cascades, as the schema requires.) Never store passwords,
    tokens, session keys, API keys or raw AI responses in `changes`
    (apps/workspaces/audit.py filters them)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="audit_logs")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        on_delete=models.SET_NULL,
        related_name="audit_logs",
    )  # NULL for system actions
    # invoice, payment, party, document, workspace, custom_field_definition
    entity_type = models.CharField(max_length=50)
    entity_id = models.UUIDField()
    # created, updated, confirmed, deleted, archived, unarchived, payment_added,
    # payment_updated, payment_deleted, overpayment_confirmed
    action = models.CharField(max_length=50)
    changes = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "audit_logs"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["workspace", "entity_type", "entity_id"]),
            models.Index(fields=["workspace", "-created_at"]),
        ]

    def __str__(self) -> str:
        return f"{self.entity_type}:{self.entity_id} {self.action}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionError("Audit log entries are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionError("Audit log entries can't be deleted.")
