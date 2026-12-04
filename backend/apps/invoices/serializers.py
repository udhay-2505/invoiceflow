"""Invoice serializers.

Amounts leave the API as decimal strings ("1234.50") and arrive the same way; they're
stored as integer paise via utils/money.py. Status fields are derived, never stored.
Every serializer here expects `workspace` in its context.
"""

from __future__ import annotations

import re

from rest_framework import serializers

from apps.documents.models import Document
from apps.invoices import services
from apps.invoices.models import Invoice
from apps.parties.models import Party
from invoiceflow.utils.exceptions import WorkspaceScopeError
from utils.money import from_paise, to_paise

CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
# Plain decimal only: no exponents ("1e5"), underscores or bare ".5".
DECIMAL_RE = re.compile(r"^-?\d+(\.\d+)?$")
AMOUNT_MAX_INTEGER_DIGITS = 13
# (API field name, model field name)
AMOUNT_FIELDS = [
    ("subtotal", "subtotal_paise"),
    ("discount", "discount_paise"),
    ("tax_amount", "tax_amount_paise"),
    ("total", "total_paise"),
]


def paise_to_str(paise: int | None) -> str | None:
    return None if paise is None else str(from_paise(paise))


class DocumentSummarySerializer(serializers.ModelSerializer):
    file_url = serializers.SerializerMethodField()

    class Meta:
        model = Document
        fields = ["id", "original_filename", "mime_type", "size_bytes", "created_at", "file_url"]

    def get_file_url(self, document: Document) -> str:
        return f"/api/documents/{document.id}/file/"


class InvoiceSerializer(serializers.ModelSerializer):
    """Read shape for list and detail."""

    party = serializers.SerializerMethodField()
    documents = DocumentSummarySerializer(many=True, read_only=True)

    class Meta:
        model = Invoice
        fields = [
            "id",
            "direction",
            "invoice_number",
            "invoice_date",
            "due_date",
            "currency",
            "description",
            "review_status",
            "is_duplicate_flag",
            "party",
            "documents",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_party(self, invoice: Invoice) -> dict | None:
        if invoice.party is None:
            return None
        return {"id": str(invoice.party.id), "display_name": invoice.party.display_name}

    def to_representation(self, invoice: Invoice) -> dict:
        data = super().to_representation(invoice)
        for api_name, model_name in AMOUNT_FIELDS:
            data[api_name] = paise_to_str(getattr(invoice, model_name))
        data.update(self._status(invoice))
        return data

    def _status(self, invoice: Invoice) -> dict:
        # List querysets carry SQL annotations (services.annotate_status); a single
        # invoice is derived in Python. Both come from utils/status.py.
        if hasattr(invoice, "payment_status") and invoice.total_paise:
            return {
                "payment_status": invoice.payment_status,
                "timing_status": invoice.timing_status,
                "display_badge": invoice.display_badge,
                "amount_paid": paise_to_str(invoice.amount_paid_paise),
                "outstanding": paise_to_str(invoice.outstanding_paise),
                "overpaid": paise_to_str(invoice.overpaid_paise),
            }
        status = services.status_for(invoice, self.context["workspace"])
        if status is None:  # pending review without a total yet
            return {
                "payment_status": None,
                "timing_status": None,
                "display_badge": None,
                "amount_paid": None,
                "outstanding": None,
                "overpaid": None,
                "days_until_due": None,
                "days_overdue": None,
            }
        return {
            "payment_status": status.payment_status,
            "timing_status": status.timing_status,
            "display_badge": status.display_badge,
            "amount_paid": paise_to_str(status.amount_paid_paise),
            "outstanding": paise_to_str(status.outstanding_paise),
            "overpaid": paise_to_str(status.overpaid_paise),
            "days_until_due": status.days_until_due,
            "days_overdue": status.days_overdue,
        }


class AmountField(serializers.Field):
    """Decimal string in rupees -> integer paise (round half up). Blank/null -> None.

    A plain Field (not CharField) so string validators never run on the converted int.
    """

    MAX_INPUT_LENGTH = 30

    def __init__(self, *, positive: bool = False, **kwargs):
        self.positive = positive
        kwargs.setdefault("required", False)
        kwargs.setdefault("allow_null", True)
        super().__init__(**kwargs)

    def to_representation(self, value):
        return paise_to_str(value)

    def to_internal_value(self, data) -> int | None:
        if isinstance(data, bool) or not isinstance(data, str | int):
            raise serializers.ValidationError("Enter the amount as a decimal string, e.g. 1234.50.")
        text = str(data).replace(",", "").strip()
        if text == "":
            return None
        if len(text) > self.MAX_INPUT_LENGTH:
            raise serializers.ValidationError("This amount is too long.")
        if not DECIMAL_RE.match(text):
            raise serializers.ValidationError("Enter a valid amount, e.g. 1234.50.")
        try:
            paise = to_paise(text)
        except ValueError as exc:
            raise serializers.ValidationError("Enter a valid amount, e.g. 1234.50.") from exc
        if paise < 0:
            raise serializers.ValidationError("Amount can't be negative.")
        if self.positive and paise == 0:
            raise serializers.ValidationError("Amount must be greater than zero.")
        if abs(paise) >= 10 ** (AMOUNT_MAX_INTEGER_DIGITS + 2):
            raise serializers.ValidationError("This amount is too large.")
        return paise


class InvoiceUpdateSerializer(serializers.Serializer):
    """PUT /api/invoices/{id}/ — review/edit fields. Omitted fields are left unchanged.

    review_status and is_duplicate_flag are never writable here.
    """

    party_id = serializers.UUIDField(required=False, allow_null=True)
    direction = serializers.ChoiceField(choices=Invoice.Direction.choices, required=False)
    invoice_number = serializers.CharField(
        max_length=100, required=False, allow_blank=True, allow_null=True
    )
    invoice_date = serializers.DateField(required=False, allow_null=True)
    due_date = serializers.DateField(required=False, allow_null=True)
    currency = serializers.CharField(max_length=3, min_length=3, required=False)
    description = serializers.CharField(
        max_length=5000, required=False, allow_blank=True, trim_whitespace=True
    )
    subtotal = AmountField()
    discount = AmountField()
    tax_amount = AmountField()
    total = AmountField(positive=True)

    def validate_currency(self, value: str) -> str:
        value = value.strip().upper()
        if not CURRENCY_RE.match(value):
            raise serializers.ValidationError("Use a 3-letter ISO currency code, e.g. INR.")
        return value

    def validate_invoice_number(self, value: str | None) -> str | None:
        value = (value or "").strip()
        return value or None  # blank numbers are stored as NULL

    def validate_party_id(self, value):
        if value is None:
            return None
        party = Party.objects.filter(pk=value).only("id", "workspace_id").first()
        if party is None:
            raise serializers.ValidationError("Unknown party.")
        if party.workspace_id != self.context["workspace"].id:
            raise WorkspaceScopeError("That party belongs to another workspace.")
        return value

    def validate(self, attrs: dict) -> dict:
        invoice: Invoice = self.instance

        def final(field: str):
            return attrs[field] if field in attrs else getattr(invoice, field)

        invoice_date, due_date = final("invoice_date"), final("due_date")
        if invoice_date and due_date and due_date < invoice_date:
            raise serializers.ValidationError(
                {"due_date": ["Due date can't be before the invoice date."]}
            )

        if invoice.is_confirmed:
            # A confirmed invoice must stay confirmable.
            errors = {}
            if "party_id" in attrs and attrs["party_id"] is None:
                errors["party_id"] = ["A confirmed invoice needs a party."]
            if "total" in attrs and attrs["total"] is None:
                errors["total"] = ["A confirmed invoice needs a total."]
            if errors:
                raise serializers.ValidationError(errors)
        return attrs

    def update(self, invoice: Invoice, validated_data: dict) -> Invoice:
        for field in ("direction", "invoice_number", "invoice_date", "due_date", "currency"):
            if field in validated_data:
                setattr(invoice, field, validated_data[field])
        if "description" in validated_data:
            invoice.description = validated_data["description"]
        if "party_id" in validated_data:
            invoice.party_id = validated_data["party_id"]
        for api_name, model_name in AMOUNT_FIELDS:
            if api_name in validated_data:
                value = validated_data[api_name]
                # discount/tax are NOT NULL in the schema; blank means zero.
                if value is None and model_name in ("discount_paise", "tax_amount_paise"):
                    value = 0
                setattr(invoice, model_name, value)
        invoice.save()
        services.refresh_duplicate_flag(invoice)
        return invoice
