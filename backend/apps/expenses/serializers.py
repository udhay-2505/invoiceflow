"""Expense API shapes. Money in and out as decimal strings ("1234.50"), stored as paise."""

from __future__ import annotations

from rest_framework import serializers

from apps.expenses.models import (
    CATEGORY_LABELS,
    EXPENSE_CATEGORIES,
    PAYMENT_METHODS,
    Expense,
    ExpenseReceipt,
)
from apps.parties.models import Party
from apps.parties.validators import FieldFormatError, clean_gstin
from invoiceflow.utils.fields import AmountField


class ReceiptSerializer(serializers.ModelSerializer):
    uploaded_by_name = serializers.SerializerMethodField()
    download_url = serializers.SerializerMethodField()

    class Meta:
        model = ExpenseReceipt
        fields = [
            "id",
            "file_name",
            "file_size",
            "mime_type",
            "uploaded_at",
            "uploaded_by_name",
            "download_url",
        ]
        read_only_fields = fields

    def get_uploaded_by_name(self, receipt: ExpenseReceipt) -> str | None:
        user = receipt.uploaded_by
        return (user.name or user.email) if user else None

    def get_download_url(self, receipt: ExpenseReceipt) -> str:
        return f"/api/expenses/{receipt.expense_id}/receipts/{receipt.id}/download/"


class ExpenseSerializer(serializers.ModelSerializer):
    """List + create/update. Totals are computed server-side (total = amount + tax)."""

    amount = AmountField(source="amount_paise", positive=True, required=True, allow_null=False)
    tax = AmountField(source="tax_paise", required=False, allow_null=False)
    total = AmountField(source="total_paise", read_only=True)
    category = serializers.ChoiceField(choices=EXPENSE_CATEGORIES)
    category_label = serializers.SerializerMethodField()
    payment_method = serializers.ChoiceField(choices=PAYMENT_METHODS)
    party_id = serializers.UUIDField(required=False, allow_null=True, write_only=True)
    party = serializers.SerializerMethodField()
    receipt_count = serializers.SerializerMethodField()
    created_by_name = serializers.SerializerMethodField()

    class Meta:
        model = Expense
        fields = [
            "id",
            "title",
            "category",
            "category_label",
            "amount",
            "tax",
            "total",
            "currency",
            "date",
            "payment_method",
            "vendor_name",
            "vendor_gstin",
            "reference_number",
            "notes",
            "is_billable",
            "party_id",
            "party",
            "receipt_count",
            "created_by_name",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "currency", "created_at", "updated_at"]
        extra_kwargs = {
            "title": {"allow_blank": False},
            "vendor_name": {"required": False},
            "vendor_gstin": {"required": False},
            "reference_number": {"required": False},
            "notes": {"required": False},
        }

    def get_category_label(self, expense: Expense) -> str:
        return CATEGORY_LABELS.get(expense.category, expense.category)

    def get_party(self, expense: Expense) -> dict | None:
        party = expense.party
        return {"id": str(party.id), "name": party.display_name} if party else None

    def get_receipt_count(self, expense: Expense) -> int:
        annotated = getattr(expense, "receipt_total", None)
        return annotated if annotated is not None else expense.receipts.count()

    def get_created_by_name(self, expense: Expense) -> str | None:
        user = expense.created_by
        return (user.name or user.email) if user else None

    def validate_title(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Enter a title.")
        return value

    def validate_vendor_gstin(self, value: str) -> str:
        if not value or not value.strip():
            return ""
        try:
            return clean_gstin(value)
        except FieldFormatError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate(self, attrs: dict) -> dict:
        instance: Expense | None = self.instance
        workspace = self.context["workspace"]

        # party: must be in this workspace; only kept while the expense is billable
        if "party_id" in attrs:
            party_id = attrs.pop("party_id")
            if party_id is None:
                attrs["party"] = None
            else:
                party = Party.objects.filter(workspace=workspace, pk=party_id).first()
                if party is None:
                    raise serializers.ValidationError({"party_id": ["Party not found."]})
                attrs["party"] = party
        billable = attrs.get("is_billable", instance.is_billable if instance else False)
        if not billable:
            attrs["party"] = None

        # total = amount + tax, always computed here (never taken from the client)
        amount = attrs.get("amount_paise", instance.amount_paise if instance else None)
        tax = attrs.get("tax_paise", instance.tax_paise if instance else 0)
        if tax is None:
            tax = 0
            attrs["tax_paise"] = 0
        if amount is not None:
            attrs["total_paise"] = amount + tax
        return attrs


class ExpenseDetailSerializer(ExpenseSerializer):
    receipts = ReceiptSerializer(many=True, read_only=True)

    class Meta(ExpenseSerializer.Meta):
        fields = [*ExpenseSerializer.Meta.fields, "receipts"]
