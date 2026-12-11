"""Expenses (Phase 16): outgoing costs with optional receipt files. Money is integer paise."""

import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

EXPENSE_CATEGORIES = [
    ("office_supplies", "Office Supplies"),
    ("travel", "Travel & Transport"),
    ("meals", "Meals & Entertainment"),
    ("software", "Software & Subscriptions"),
    ("utilities", "Utilities"),
    ("rent", "Rent & Facilities"),
    ("salaries", "Salaries & Wages"),
    ("marketing", "Marketing & Advertising"),
    ("equipment", "Equipment & Hardware"),
    ("professional_services", "Professional Services"),
    ("taxes", "Taxes & Fees"),
    ("other", "Other"),
]
CATEGORY_LABELS = dict(EXPENSE_CATEGORIES)

PAYMENT_METHODS = [
    ("cash", "Cash"),
    ("bank_transfer", "Bank Transfer"),
    ("upi", "UPI"),
    ("credit_card", "Credit Card"),
    ("debit_card", "Debit Card"),
    ("cheque", "Cheque"),
    ("other", "Other"),
]


class Expense(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    workspace = models.ForeignKey(
        "workspaces.Workspace", on_delete=models.CASCADE, related_name="expenses"
    )
    title = models.CharField(max_length=255)
    category = models.CharField(max_length=50, choices=EXPENSE_CATEGORIES, default="other")
    amount_paise = models.BigIntegerField()  # always positive; never float
    tax_paise = models.BigIntegerField(default=0)  # GST or other tax on this expense
    total_paise = models.BigIntegerField()  # = amount_paise + tax_paise, stored for queries
    currency = models.CharField(max_length=10, default="INR")
    date = models.DateField()
    payment_method = models.CharField(max_length=30, choices=PAYMENT_METHODS, default="other")
    vendor_name = models.CharField(max_length=255, blank=True)
    vendor_gstin = models.CharField(max_length=20, blank=True)  # for GST input credit
    reference_number = models.CharField(max_length=100, blank=True)  # vendor's bill number
    notes = models.TextField(blank=True)
    is_billable = models.BooleanField(default=False)  # future: bill it on an invoice
    party = models.ForeignKey(
        "parties.Party",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="expenses",
    )  # the client this expense is billable to (only when is_billable)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="expenses_created",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "expenses"
        ordering = ["-date", "-created_at"]
        indexes = [
            models.Index(fields=["workspace", "date"]),
            models.Index(fields=["workspace", "category"]),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(amount_paise__gt=0), name="expense_amount_positive"),
            models.CheckConstraint(condition=Q(tax_paise__gte=0), name="expense_tax_not_negative"),
            models.CheckConstraint(
                condition=Q(total_paise=F("amount_paise") + F("tax_paise")),
                name="expense_total_is_amount_plus_tax",
            ),
            models.CheckConstraint(
                condition=Q(category__in=[c for c, _ in EXPENSE_CATEGORIES]),
                name="expense_category_valid",
            ),
            models.CheckConstraint(
                condition=Q(payment_method__in=[m for m, _ in PAYMENT_METHODS]),
                name="expense_payment_method_valid",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.title} ({self.date})"


class ExpenseReceipt(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    expense = models.ForeignKey(Expense, on_delete=models.CASCADE, related_name="receipts")
    workspace = models.ForeignKey(
        "workspaces.Workspace", on_delete=models.CASCADE, related_name="expense_receipts"
    )
    file_name = models.CharField(max_length=255)
    file_size = models.IntegerField()
    mime_type = models.CharField(max_length=100)
    storage_path = models.CharField(max_length=500)  # StorageBackend key
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name="expense_receipts",
    )

    class Meta:
        db_table = "expense_receipts"
        ordering = ["uploaded_at"]

    def __str__(self) -> str:
        return self.file_name
