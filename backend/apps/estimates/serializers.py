"""Estimate input validation. Lines reuse the invoice line serializer (same rules, same
maths); totals are never accepted from the client."""

from __future__ import annotations

from rest_framework import serializers

from apps.invoices.serializers import (
    CURRENCY_RE,
    LineItemsField,
    check_line_totals,
)
from apps.parties.models import Party
from invoiceflow.utils.exceptions import WorkspaceScopeError


class EstimateWriteSerializer(serializers.Serializer):
    """POST (all required fields) and PUT (partial: omitted fields keep their values)."""

    party_id = serializers.UUIDField(required=False, allow_null=True)
    estimate_number = serializers.CharField(
        max_length=50, required=False, allow_blank=True, allow_null=True
    )
    estimate_date = serializers.DateField()
    valid_until = serializers.DateField(required=False, allow_null=True)
    currency = serializers.CharField(max_length=3, min_length=3, required=False)
    notes = serializers.CharField(
        max_length=5000, required=False, allow_blank=True, trim_whitespace=True
    )
    terms = serializers.CharField(
        max_length=5000, required=False, allow_blank=True, trim_whitespace=True
    )
    line_items = LineItemsField()

    def validate_currency(self, value: str) -> str:
        value = value.strip().upper()
        if not CURRENCY_RE.match(value):
            raise serializers.ValidationError("Use a 3-letter ISO currency code, e.g. INR.")
        return value

    def validate_estimate_number(self, value: str | None) -> str | None:
        return (value or "").strip() or None  # blank -> auto-generate (create only)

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
        estimate = self.instance
        estimate_date = attrs.get("estimate_date") or (estimate and estimate.estimate_date)
        valid_until = (
            attrs["valid_until"]
            if "valid_until" in attrs
            else (estimate.valid_until if estimate else None)
        )
        if estimate_date and valid_until and valid_until < estimate_date:
            raise serializers.ValidationError(
                {"valid_until": ["Valid until can't be before the estimate date."]}
            )
        if estimate is not None and "estimate_number" in attrs and not attrs["estimate_number"]:
            raise serializers.ValidationError({"estimate_number": ["Enter an estimate number."]})
        if "line_items" in attrs:
            check_line_totals(attrs["line_items"])
        return attrs


class PortalResponseSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["accept", "reject"])
    message = serializers.CharField(
        max_length=1000, required=False, allow_blank=True, trim_whitespace=True, default=""
    )
