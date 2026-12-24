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
    # The recurring schedule that generated this invoice, if any. SET_NULL: deleting a
    # schedule never deletes the invoices it produced.
    recurring_invoice = models.ForeignKey(
        "RecurringInvoice",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="generated_invoices",
    )
    # Phase 12: signed portal link (TimestampSigner, 30 days) and when it was last emailed.
    share_token = models.CharField(max_length=255, blank=True, default="")
    email_sent_at = models.DateTimeField(null=True, blank=True)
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


class GstTaxType(models.TextChoices):
    """How a line's GST is levied. The rate (tax_rate_bps) is always the total GST rate;
    the CGST/SGST/IGST split is derived (apps/invoices/line_items.py), never stored."""

    IGST = "igst", "IGST"  # inter-state: one IGST levy at the full rate
    CGST_SGST = "cgst_sgst", "CGST + SGST"  # intra-state: half the rate each


GST_FIELDS_HELP = "HSN for goods, SAC for services."


class InvoiceLineItem(models.Model):
    """One line of a manually created invoice. Amounts are computed server-side
    (apps/invoices/line_items.py); the invoice's totals are the sum of its lines."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="invoice_line_items"
    )
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="line_items")
    # Null for a free-text line, or if the catalog item is later removed.
    item = models.ForeignKey(
        "items.Item",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="invoice_lines",
    )
    position = models.PositiveIntegerField(default=0)  # display order within the invoice
    description = models.CharField(max_length=500)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    unit_price_paise = models.BigIntegerField()  # integer paise, never float
    tax_rate_bps = models.IntegerField(default=0)  # basis points: 1800 = 18%
    discount_bps = models.IntegerField(default=0)  # basis points: 1000 = 10%
    hsn_sac_code = models.CharField(max_length=20, blank=True, help_text=GST_FIELDS_HELP)
    tax_type = models.CharField(max_length=10, choices=GstTaxType.choices, default=GstTaxType.IGST)
    # Computed server-side from the fields above; never taken from the client.
    subtotal_paise = models.BigIntegerField(default=0)  # unit price x quantity
    discount_paise = models.BigIntegerField(default=0)
    tax_amount_paise = models.BigIntegerField(default=0)
    line_total_paise = models.BigIntegerField(default=0)

    class Meta:
        db_table = "invoice_line_items"
        ordering = ["position", "id"]
        indexes = [models.Index(fields=["workspace", "invoice"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="invoice_line_items_quantity_positive"
            ),
            models.CheckConstraint(
                condition=Q(unit_price_paise__gte=0),
                name="invoice_line_items_unit_price_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(tax_rate_bps__gte=0) & Q(tax_rate_bps__lte=10000),
                name="invoice_line_items_tax_rate_range",
            ),
            models.CheckConstraint(
                condition=Q(discount_bps__gte=0) & Q(discount_bps__lte=10000),
                name="invoice_line_items_discount_range",
            ),
            models.CheckConstraint(
                condition=Q(tax_type__in=["igst", "cgst_sgst"]),
                name="invoice_line_items_tax_type_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.description


class ShippingDetails(models.Model):
    """Optional shipping/logistics data for an invoice. An invoice with this row is a
    "shipping" invoice (different PDF); without it, a standard one. Workspace-scoped through
    its invoice. Derived on every save (apps/invoices/shipping.py): financial_year from the
    invoice date, state_code from the workspace GSTIN, roundoff_amount from the line total.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    invoice = models.OneToOneField(
        Invoice, on_delete=models.CASCADE, related_name="shipping_details"
    )

    # Consignee (shipped to)
    consignee_name = models.CharField(max_length=200, blank=True)
    consignee_address = models.TextField(blank=True)
    consignee_gstin = models.CharField(max_length=15, blank=True)
    consignee_state = models.CharField(max_length=100, blank=True)
    consignee_state_code = models.CharField(max_length=5, blank=True)

    # Shipment
    port = models.CharField(max_length=200, blank=True)
    vessel_flight = models.CharField(max_length=200, blank=True)
    weight = models.CharField(max_length=50, blank=True)  # e.g. "154.752 MTS"
    containers_count = models.CharField(max_length=50, blank=True)  # e.g. "6 CONT"
    cargo_description = models.CharField(max_length=200, blank=True)
    be_number = models.CharField(max_length=100, blank=True)  # Bill of Entry No.
    bl_number = models.CharField(max_length=100, blank=True)  # Bill of Lading No.
    doc_number = models.CharField(max_length=100, blank=True)
    transport_from = models.CharField(max_length=200, blank=True)
    transport_to = models.CharField(max_length=200, blank=True)
    container_numbers = models.JSONField(default=list, blank=True)  # ["EGHU8299816", ...]

    # Invoice metadata
    financial_year = models.CharField(max_length=10, blank=True)  # "2026-27" (derived)
    invoice_number_prefix = models.CharField(max_length=20, blank=True)  # "IMP/26-27/"
    state = models.CharField(max_length=100, blank=True)  # sender's state
    state_code = models.CharField(max_length=5, blank=True)  # derived from workspace GSTIN

    # Signatory
    signatory_name = models.CharField(max_length=200, blank=True)
    signatory_designation = models.CharField(max_length=100, blank=True)
    jurisdiction = models.CharField(max_length=200, blank=True)

    # Bank details for this invoice
    bank_account_name = models.CharField(max_length=200, blank=True)
    bank_account_number = models.CharField(max_length=50, blank=True)
    bank_account_type = models.CharField(max_length=50, blank=True)  # "CURRENT A/C"
    bank_ifsc = models.CharField(max_length=20, blank=True)
    bank_address = models.TextField(blank=True)

    # Paise added to the line total to reach a whole rupee (-49..50); included in the
    # invoice's total_paise. Derived, never taken from the client.
    roundoff_amount = models.BigIntegerField(default=0)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "invoice_shipping_details"
        constraints = [
            models.CheckConstraint(
                condition=Q(roundoff_amount__gte=-49) & Q(roundoff_amount__lte=50),
                name="shipping_roundoff_under_a_rupee",
            ),
        ]

    def __str__(self) -> str:
        return f"Shipping details for {self.invoice_id}"


class RecurringInvoice(models.Model):
    """A schedule that generates an invoice every week / month / quarter / year.

    `python manage.py generate_recurring_invoices` (run daily) creates a pending-review
    invoice for each due occurrence and advances next_date. Occurrences are counted from
    start_date (apps/invoices/recurring.py), so a schedule starting on the 31st falls on
    the last day of shorter months without drifting. is_active is the user's pause switch;
    the displayed status (active / paused / ended) is derived, never stored.
    """

    class Frequency(models.TextChoices):
        WEEKLY = "weekly", "Weekly"
        MONTHLY = "monthly", "Monthly"
        QUARTERLY = "quarterly", "Quarterly"
        YEARLY = "yearly", "Yearly"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="recurring_invoices"
    )
    party = models.ForeignKey(Party, on_delete=models.RESTRICT, related_name="recurring_invoices")
    direction = models.CharField(max_length=10, choices=Invoice.Direction.choices)
    frequency = models.CharField(max_length=10, choices=Frequency.choices)
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)  # None = runs indefinitely
    next_date = models.DateField()  # date the next invoice will be generated
    # Each generated invoice is due this many days after its invoice date.
    payment_terms_days = models.PositiveIntegerField(default=30)
    is_active = models.BooleanField(default=True)
    description = models.TextField(blank=True)
    currency = models.CharField(max_length=3, default="INR")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="recurring_invoices_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "recurring_invoices"
        indexes = [
            models.Index(fields=["workspace", "is_active"]),
            models.Index(fields=["workspace", "next_date"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(direction__in=["incoming", "outgoing"]),
                name="recurring_invoice_direction_valid",
            ),
            models.CheckConstraint(
                condition=Q(frequency__in=["weekly", "monthly", "quarterly", "yearly"]),
                name="recurring_invoice_frequency_valid",
            ),
            models.CheckConstraint(
                condition=Q(end_date__isnull=True) | Q(end_date__gte=models.F("start_date")),
                name="recurring_invoice_end_after_start",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.get_frequency_display()} invoice for {self.party_id}"


class RecurringInvoiceLineItem(models.Model):
    """One line of a recurring schedule: the inputs only. Amounts are computed with the
    invoice maths (apps/invoices/line_items.py) each time an invoice is generated."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        Workspace, on_delete=models.CASCADE, related_name="recurring_invoice_line_items"
    )
    recurring_invoice = models.ForeignKey(
        RecurringInvoice, on_delete=models.CASCADE, related_name="line_items"
    )
    # Null for a free-text line, or if the catalog item is later removed.
    item = models.ForeignKey(
        "items.Item",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="recurring_invoice_lines",
    )
    position = models.PositiveIntegerField(default=0)
    description = models.CharField(max_length=500)
    quantity = models.DecimalField(max_digits=10, decimal_places=3)
    unit_price_paise = models.BigIntegerField()  # integer paise, never float
    tax_rate_bps = models.IntegerField(default=0)  # basis points: 1800 = 18%
    discount_bps = models.IntegerField(default=0)  # basis points: 1000 = 10%
    hsn_sac_code = models.CharField(max_length=20, blank=True, help_text=GST_FIELDS_HELP)
    tax_type = models.CharField(max_length=10, choices=GstTaxType.choices, default=GstTaxType.IGST)

    class Meta:
        db_table = "recurring_invoice_line_items"
        ordering = ["position", "id"]
        indexes = [models.Index(fields=["workspace", "recurring_invoice"])]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0), name="recurring_line_items_quantity_positive"
            ),
            models.CheckConstraint(
                condition=Q(unit_price_paise__gte=0),
                name="recurring_line_items_unit_price_non_negative",
            ),
            models.CheckConstraint(
                condition=Q(tax_rate_bps__gte=0) & Q(tax_rate_bps__lte=10000),
                name="recurring_line_items_tax_rate_range",
            ),
            models.CheckConstraint(
                condition=Q(discount_bps__gte=0) & Q(discount_bps__lte=10000),
                name="recurring_line_items_discount_range",
            ),
            models.CheckConstraint(
                condition=Q(tax_type__in=["igst", "cgst_sgst"]),
                name="recurring_line_items_tax_type_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.description


class ReminderLog(models.Model):
    """One automated payment reminder email (python manage.py send_reminders).

    Each reminder_type is sent at most once per invoice (and at most one reminder per invoice
    per day): the command checks this table before sending, so reruns send nothing new.
    """

    class ReminderType(models.TextChoices):
        # Phase 13 cadence: each is sent at most once per invoice.
        DUE_SOON = "due_soon", "Due soon"
        DUE_TODAY = "due_today", "Due today"
        OVERDUE_1 = "overdue_1", "1 day overdue"
        OVERDUE_3 = "overdue_3", "3 days overdue"
        OVERDUE_7 = "overdue_7", "7 days overdue"
        OVERDUE_14 = "overdue_14", "14 days overdue"
        OVERDUE_30 = "overdue_30", "30 days overdue"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(Workspace, on_delete=models.CASCADE, related_name="reminders")
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="reminders")
    sent_at = models.DateTimeField(auto_now_add=True)
    sent_to = models.CharField(max_length=255)
    reminder_type = models.CharField(max_length=20, choices=ReminderType.choices)

    class Meta:
        db_table = "reminder_logs"
        ordering = ["-sent_at"]
        indexes = [
            models.Index(fields=["invoice", "sent_at"]),
            models.Index(fields=["invoice", "reminder_type"]),
        ]

    def __str__(self) -> str:
        return f"{self.reminder_type} reminder for {self.invoice_id}"
