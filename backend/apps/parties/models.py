"""Parties (customers / suppliers) and their workspace-defined custom fields."""

import uuid

from django.db import models

from apps.workspaces.models import Workspace


class CustomFieldDefinition(models.Model):
    """Workspace-level template for an extra field shown on every party."""

    class FieldType(models.TextChoices):
        TEXT = "text", "Text"
        NUMBER = "number", "Number"
        DATE = "date", "Date"
        DROPDOWN = "dropdown", "Dropdown"

    class Format(models.TextChoices):
        """Optional extra validation on top of field_type (see apps/parties/validators.py)."""

        NONE = "", "None"
        PAN = "pan", "PAN"
        GSTIN = "gstin", "GSTIN"
        EMAIL = "email", "Email"
        PHONE = "phone", "Phone"
        AMOUNT = "amount", "Amount"
        INTEGER = "integer", "Whole number"

    # Which formats each field type accepts; mirrored by a DB CHECK constraint below.
    FORMATS_BY_TYPE: dict[str, tuple[str, ...]] = {
        "text": ("pan", "gstin", "email", "phone"),
        "number": ("amount", "integer"),
        "date": (),
        "dropdown": (),
    }

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="custom_field_definitions"
    )
    label = models.CharField(max_length=100)
    field_type = models.CharField(max_length=20, choices=FieldType.choices)
    format = models.CharField(max_length=20, choices=Format.choices, blank=True, default="")
    # Non-empty list of strings when field_type is dropdown, NULL otherwise (validated app-level).
    dropdown_options = models.JSONField(null=True, blank=True)
    is_required = models.BooleanField(default=False)
    sort_order = models.IntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "custom_field_definitions"
        ordering = ["sort_order", "created_at"]
        indexes = [models.Index(fields=["workspace", "sort_order"])]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(field_type__in=["text", "number", "date", "dropdown"]),
                name="custom_field_definition_field_type_valid",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(format="")
                    | models.Q(field_type="text", format__in=["pan", "gstin", "email", "phone"])
                    | models.Q(field_type="number", format__in=["amount", "integer"])
                ),
                name="custom_field_definition_format_matches_type",
            ),
        ]

    def __str__(self) -> str:
        return self.label


class Party(models.Model):
    class Type(models.TextChoices):
        CUSTOMER = "customer", "Customer"
        SUPPLIER = "supplier", "Supplier"
        BOTH = "both", "Customer & supplier"
        OTHER = "other", "Other"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="parties")
    type = models.CharField(max_length=20, choices=Type.choices)
    # Free-text label when type is 'other' (e.g. "Transporter"); empty for every other type.
    custom_type = models.CharField(max_length=100, blank=True, default="")
    display_name = models.CharField(max_length=255)
    company_name = models.CharField(max_length=255, blank=True)
    contact_person = models.CharField(max_length=255, blank=True)
    email = models.EmailField(max_length=255, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    billing_address = models.TextField(blank=True)
    gstin = models.CharField(max_length=15, blank=True)
    pan = models.CharField(max_length=10, blank=True, default="")
    bank_account_number = models.CharField(max_length=50, blank=True)
    notes = models.TextField(blank=True)
    is_archived = models.BooleanField(default=False)
    # Phase 13: automated payment reminders opt-out (set via the email's unsubscribe link or
    # by the workspace), and the signed client-portal link (cleared to revoke).
    reminder_opt_out = models.BooleanField(default=False)
    reminder_opt_out_at = models.DateTimeField(null=True, blank=True)
    portal_token = models.CharField(max_length=500, blank=True, default="")
    portal_token_created_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "parties"
        ordering = ["display_name"]
        indexes = [
            models.Index(fields=["workspace", "is_archived"]),
            models.Index(fields=["workspace", "display_name"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(type__in=["customer", "supplier", "both", "other"]),
                name="party_type_valid",
            ),
            models.CheckConstraint(
                condition=(
                    (models.Q(type="other") & ~models.Q(custom_type=""))
                    | (~models.Q(type="other") & models.Q(custom_type=""))
                ),
                name="party_custom_type_only_for_other",
            ),
        ]

    def __str__(self) -> str:
        return self.display_name


class CustomFieldValue(models.Model):
    """One party's value for one custom field. All types are stored as text (see services)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    # Denormalised; always equals party.workspace and definition.workspace (checked app-level).
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="custom_field_values"
    )
    party = models.ForeignKey(Party, on_delete=models.CASCADE, related_name="custom_values")
    definition = models.ForeignKey(
        CustomFieldDefinition, on_delete=models.CASCADE, related_name="values"
    )
    value_text = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "custom_field_values"
        constraints = [
            models.UniqueConstraint(
                fields=["party", "definition"], name="custom_field_value_party_definition_uniq"
            ),
        ]

    def __str__(self) -> str:
        return f"{self.definition_id}={self.value_text!r}"
