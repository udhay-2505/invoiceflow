"""Invoice serializers.

Amounts leave the API as decimal strings ("1234.50") and arrive the same way; they're
stored as integer paise via utils/money.py. Status fields are derived, never stored.
Every serializer here expects `workspace` in its context.
"""

from __future__ import annotations

import re
from decimal import Decimal

from rest_framework import serializers

from apps.documents.models import Document
from apps.invoices import gst, line_items, services, shipping
from apps.invoices.models import GstTaxType, Invoice, RecurringInvoice
from apps.items.models import Item
from apps.parties.models import Party
from apps.parties.validators import FieldFormatError, clean_gstin
from invoiceflow.utils.exceptions import WorkspaceScopeError
from invoiceflow.utils.fields import AmountField, paise_to_str

CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
HSN_SAC_RE = re.compile(r"^[A-Z0-9]*$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
CONTAINER_RE = re.compile(r"^[A-Z0-9-]{1,30}$")
# (API field name, model field name)
AMOUNT_FIELDS = [
    ("subtotal", "subtotal_paise"),
    ("discount", "discount_paise"),
    ("tax_amount", "tax_amount_paise"),
    ("total", "total_paise"),
]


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
            "is_archived",
            "email_sent_at",
            "party",
            "documents",
            "created_at",
            "updated_at",
        ]
        read_only_fields = fields

    def get_party(self, invoice: Invoice) -> dict | None:
        if invoice.party is None:
            return None
        return {
            "id": str(invoice.party.id),
            "display_name": invoice.party.display_name,
            "email": invoice.party.email,
        }

    def to_representation(self, invoice: Invoice) -> dict:
        data = super().to_representation(invoice)
        for api_name, model_name in AMOUNT_FIELDS:
            data[api_name] = paise_to_str(getattr(invoice, model_name))
        data.update(self._status(invoice))
        data.update(self._tax_type_suggestion(invoice))
        details = shipping.get_details(invoice)
        data["invoice_type"] = "shipping" if details else "standard"
        # As printed: "IMP/26-27/045" for a shipping invoice with a prefix.
        data["display_number"] = (
            shipping.display_number(invoice, details, self.context.get("workspace")) or None
        )
        if self.context.get("include_line_items"):
            data["shipping_details"] = shipping.payload(details) if details else None
            # Detail responses only. Empty for invoices that came from an uploaded document.
            data["line_items"] = [
                line_items.line_item_payload(line) for line in invoice.line_items.all()
            ]
            # Derived from the lines; all zero for an uploaded invoice (no lines).
            data["gst_summary"] = line_items.gst_totals_payload(
                line_items.invoice_gst_totals(invoice.line_items.all())
            )
        return data

    def _tax_type_suggestion(self, invoice: Invoice) -> dict:
        """suggested_tax_type from the workspace's and the party's GSTINs (None without a
        party); tax_type_auto_detected is False when it's only the IGST fallback."""
        if invoice.party is None:
            return {"suggested_tax_type": None, "tax_type_auto_detected": False}
        workspace = self.context.get("workspace") or invoice.workspace
        return {
            "suggested_tax_type": gst.get_tax_type_from_gstins(
                workspace.gstin, invoice.party.gstin
            ),
            "tax_type_auto_detected": gst.tax_type_detected(workspace.gstin, invoice.party.gstin),
        }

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
    # Request flag only (not stored): accept a new total below the amount already paid.
    is_overpayment_confirmed = serializers.BooleanField(required=False, default=False)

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

        if invoice.pk and invoice.line_items.exists():
            # Amounts of a line-item invoice are computed from its lines: edit those instead.
            def changed(api_name: str, model_name: str) -> bool:
                value = attrs[api_name]
                if value is None and model_name in ("discount_paise", "tax_amount_paise"):
                    value = 0  # blank discount/tax is stored as 0
                return value != getattr(invoice, model_name)

            errors = {
                api_name: ["This invoice's amounts come from its line items. Edit the line items."]
                for api_name, model_name in AMOUNT_FIELDS
                if api_name in attrs and changed(api_name, model_name)
            }
            if errors:
                raise serializers.ValidationError(errors)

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


# --- manual invoices & line items (Phase 9) ----------------------------------------


class LineItemInputSerializer(serializers.Serializer):
    """One line as sent by the client. Totals are never accepted: they're computed.

    With item_id, description / unit_price / tax_rate_bps default to the catalog item's
    values when left out (the line keeps its own copy, so later catalog edits don't change
    existing invoices).
    """

    item_id = serializers.UUIDField(required=False, allow_null=True)
    description = serializers.CharField(
        max_length=500, required=False, allow_blank=True, trim_whitespace=True
    )
    quantity = serializers.DecimalField(max_digits=10, decimal_places=3, min_value=Decimal("0.001"))
    unit_price = AmountField()
    tax_rate_bps = serializers.IntegerField(
        required=False, allow_null=True, min_value=0, max_value=10000
    )
    discount_bps = serializers.IntegerField(required=False, min_value=0, max_value=10000)
    # HSN (goods) / SAC (services) code, optional. Spaces are dropped, letters uppercased.
    hsn_sac_code = serializers.CharField(
        max_length=40, required=False, allow_blank=True, trim_whitespace=True, default=""
    )
    # Left out: taken from the GSTINs of the workspace and the invoice's party (see gst.py).
    tax_type = serializers.ChoiceField(choices=GstTaxType.choices, required=False)

    def validate_hsn_sac_code(self, value: str) -> str:
        code = "".join(value.split()).upper()
        if len(code) > 20:
            raise serializers.ValidationError("Keep the HSN/SAC code to 20 characters.")
        if not HSN_SAC_RE.match(code):
            raise serializers.ValidationError("Use letters and digits only, e.g. 998314.")
        return code

    def validate_item_id(self, value):
        if value is None:
            return None
        item = Item.objects.filter(pk=value).first()
        if item is None:
            raise serializers.ValidationError("Unknown item.")
        if item.workspace_id != self.context["workspace"].id:
            raise WorkspaceScopeError("That item belongs to another workspace.")
        return value

    def validate(self, attrs: dict) -> dict:
        item = Item.objects.get(pk=attrs["item_id"]) if attrs.get("item_id") else None
        description = attrs.get("description") or (item.name if item else "")
        unit_price = attrs.get("unit_price")
        if unit_price is None and item is not None:
            unit_price = item.unit_price_paise
        tax_rate = attrs.get("tax_rate_bps")
        if tax_rate is None:
            tax_rate = item.gst_rate_bps if item else 0
        errors = {}
        if not description:
            errors["description"] = ["Enter a description."]
        if unit_price is None:
            errors["unit_price"] = ["Enter the unit price."]
        if errors:
            raise serializers.ValidationError(errors)
        return {
            "item": item,
            "description": description[:500],
            "quantity": attrs["quantity"],
            "unit_price_paise": unit_price,
            "tax_rate_bps": tax_rate,
            "discount_bps": attrs.get("discount_bps", 0),
            "hsn_sac_code": attrs.get("hsn_sac_code", ""),
            "tax_type": attrs.get("tax_type"),  # None: resolved when the lines are saved
        }


def _text(max_length: int, **kwargs):
    return serializers.CharField(
        max_length=max_length, required=False, allow_blank=True, trim_whitespace=True, **kwargs
    )


class ShippingDetailsSerializer(serializers.Serializer):
    """Shipping invoice details (PUT /api/invoices/{id}/shipping/, or nested in the manual
    create). Every field optional; left-out fields keep their value on update. The derived
    fields (financial_year, roundoff_amount, and state codes from GSTINs) are not accepted."""

    consignee_name = _text(200)
    consignee_address = _text(2000)
    consignee_gstin = _text(20)
    consignee_state = _text(100)
    consignee_state_code = _text(5)
    port = _text(200)
    vessel_flight = _text(200)
    weight = _text(50)
    containers_count = _text(50)
    cargo_description = _text(200)
    be_number = _text(100)
    bl_number = _text(100)
    doc_number = _text(100)
    transport_from = _text(200)
    transport_to = _text(200)
    container_numbers = serializers.ListField(
        child=serializers.CharField(max_length=40, allow_blank=True, trim_whitespace=True),
        required=False,
        max_length=500,
    )
    invoice_number_prefix = _text(20)
    state = _text(100)
    state_code = _text(5)
    signatory_name = _text(200)
    signatory_designation = _text(100)
    jurisdiction = _text(200)
    bank_account_name = _text(200)
    bank_account_number = _text(50)
    bank_account_type = _text(50)
    bank_ifsc = _text(20)
    bank_address = _text(2000)

    def validate_consignee_gstin(self, value: str) -> str:
        if not value:
            return ""
        try:
            return clean_gstin(value)
        except FieldFormatError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate_bank_ifsc(self, value: str) -> str:
        code = value.upper()
        if code and not IFSC_RE.match(code):
            raise serializers.ValidationError("Enter an 11-character IFSC, e.g. HDFC0001234.")
        return code

    def validate_container_numbers(self, value: list[str]) -> list[str]:
        numbers = ["".join(item.split()).upper() for item in value]
        numbers = [number for number in numbers if number]
        bad = [number for number in numbers if not CONTAINER_RE.match(number)]
        if bad:
            raise serializers.ValidationError(
                f"Use letters, digits and hyphens only (max 30): {', '.join(bad[:3])}."
            )
        return numbers

    def validate_bank_account_number(self, value: str) -> str:
        return "".join(value.split())

    def validate(self, attrs: dict) -> dict:
        # Nested in the manual create there is no initial_data; unknown keys are ignored there.
        initial = getattr(self, "initial_data", None)
        unknown = set(initial if isinstance(initial, dict) else {}) - set(self.fields)
        derived = unknown & {"financial_year", "roundoff_amount"}
        if derived:
            raise serializers.ValidationError(
                {name: ["This is calculated automatically."] for name in sorted(derived)}
            )
        return attrs


class LineItemsField(serializers.ListField):
    child = LineItemInputSerializer()

    def __init__(self, **kwargs):
        kwargs.setdefault("allow_empty", False)
        kwargs.setdefault("max_length", line_items.MAX_LINE_ITEMS)
        super().__init__(**kwargs)
        self.error_messages["empty"] = "Add at least one line item."
        self.error_messages["min_length"] = "Add at least one line item."


def check_line_totals(lines: list[dict]) -> None:
    """The invoice total must be positive and within the amount ceiling."""
    totals = line_items.sum_lines(
        [
            line_items.compute_line(
                line["unit_price_paise"],
                line["quantity"],
                line["tax_rate_bps"],
                line["discount_bps"],
            )
            for line in lines
        ]
    )
    if totals.total_paise <= 0:
        raise serializers.ValidationError(
            {"line_items": ["The invoice total must be greater than zero."]}
        )
    if totals.total_paise >= line_items.MAX_TOTAL_PAISE:
        raise serializers.ValidationError({"line_items": ["The invoice total is too large."]})


class ManualInvoiceSerializer(serializers.Serializer):
    """POST /api/invoices/manual/ — create a confirmed invoice from line items."""

    direction = serializers.ChoiceField(choices=Invoice.Direction.choices)
    party_id = serializers.UUIDField()
    invoice_number = serializers.CharField(
        max_length=100, required=False, allow_blank=True, allow_null=True
    )
    invoice_date = serializers.DateField()
    due_date = serializers.DateField(required=False, allow_null=True)
    currency = serializers.CharField(max_length=3, min_length=3, required=False, default="INR")
    notes = serializers.CharField(
        max_length=5000, required=False, allow_blank=True, trim_whitespace=True, default=""
    )
    line_items = LineItemsField()
    # Present (even {}) -> a shipping invoice; left out or null -> a standard one.
    shipping_details = ShippingDetailsSerializer(required=False, allow_null=True)

    def validate_currency(self, value: str) -> str:
        value = value.strip().upper()
        if not CURRENCY_RE.match(value):
            raise serializers.ValidationError("Use a 3-letter ISO currency code, e.g. INR.")
        return value

    def validate_invoice_number(self, value: str | None) -> str | None:
        return (value or "").strip() or None  # blank -> auto-generate

    def validate_party_id(self, value):
        party = Party.objects.filter(pk=value).only("id", "workspace_id").first()
        if party is None:
            raise serializers.ValidationError("Unknown party.")
        if party.workspace_id != self.context["workspace"].id:
            raise WorkspaceScopeError("That party belongs to another workspace.")
        return value

    def validate(self, attrs: dict) -> dict:
        due_date = attrs.get("due_date")
        if due_date and due_date < attrs["invoice_date"]:
            raise serializers.ValidationError(
                {"due_date": ["Due date can't be before the invoice date."]}
            )
        check_line_totals(attrs["line_items"])
        return attrs


class LineItemsReplaceSerializer(serializers.Serializer):
    """PUT /api/invoices/{id}/line-items/ — replace every line and recompute the totals."""

    line_items = LineItemsField()
    # Request flag only: accept a new total below the amount already paid.
    is_overpayment_confirmed = serializers.BooleanField(required=False, default=False)

    def validate(self, attrs: dict) -> dict:
        check_line_totals(attrs["line_items"])
        return attrs


# --- recurring invoices -------------------------------------------------------------


class RecurringInvoiceWriteSerializer(serializers.Serializer):
    """POST /api/recurring-invoices/ (all required fields) and PATCH (partial).

    next_date is never accepted: the server sets it from start_date and frequency.
    Lines use the invoice line rules; their amounts are computed at generation time.
    """

    party_id = serializers.UUIDField()
    direction = serializers.ChoiceField(choices=Invoice.Direction.choices)
    frequency = serializers.ChoiceField(choices=RecurringInvoice.Frequency.choices)
    start_date = serializers.DateField()
    end_date = serializers.DateField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False)
    description = serializers.CharField(
        max_length=5000, required=False, allow_blank=True, trim_whitespace=True
    )
    currency = serializers.CharField(max_length=3, min_length=3, required=False)
    line_items = LineItemsField()

    def validate_currency(self, value: str) -> str:
        value = value.strip().upper()
        if not CURRENCY_RE.match(value):
            raise serializers.ValidationError("Use a 3-letter ISO currency code, e.g. INR.")
        return value

    def validate_party_id(self, value):
        party = Party.objects.filter(pk=value).only("id", "workspace_id").first()
        if party is None:
            raise serializers.ValidationError("Unknown party.")
        if party.workspace_id != self.context["workspace"].id:
            raise WorkspaceScopeError("That party belongs to another workspace.")
        return value

    def validate(self, attrs: dict) -> dict:
        recurring: RecurringInvoice | None = self.instance

        def final(field: str):
            if field in attrs:
                return attrs[field]
            return getattr(recurring, field) if recurring is not None else None

        start_date, end_date = final("start_date"), final("end_date")
        if start_date and end_date and end_date < start_date:
            raise serializers.ValidationError(
                {"end_date": ["The end date can't be before the start date."]}
            )
        if "line_items" in attrs:
            check_line_totals(attrs["line_items"])
        return attrs
