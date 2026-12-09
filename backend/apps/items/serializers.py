"""Item serializer. unit_price travels as a decimal string and is stored as integer paise."""

from __future__ import annotations

import re
from decimal import Decimal

from rest_framework import serializers

from apps.items.models import Item
from invoiceflow.utils.fields import AmountField

HSN_RE = re.compile(r"^\d{4,8}$")  # HSN codes are 4/6/8 digits, SAC codes 6


def bps_to_percent(bps: int) -> str:
    """1800 -> "18.00" (display only; tax maths uses basis points)."""
    return str((Decimal(bps) / 100).quantize(Decimal("0.01")))


class ItemSerializer(serializers.ModelSerializer):
    unit_price = AmountField(source="unit_price_paise", required=True)
    gst_rate_bps = serializers.IntegerField(required=False, min_value=0, max_value=10000)
    gst_rate_percent = serializers.SerializerMethodField()

    class Meta:
        model = Item
        fields = [
            "id",
            "name",
            "description",
            "unit_price",
            "hsn_code",
            "gst_rate_bps",
            "gst_rate_percent",
            "unit",
            "is_active",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "gst_rate_percent", "created_at", "updated_at"]
        extra_kwargs = {
            "description": {"required": False, "allow_blank": True, "max_length": 5000},
            "hsn_code": {"required": False, "allow_blank": True},
            "unit": {"required": False},
            "is_active": {"required": False},
        }

    def get_gst_rate_percent(self, item: Item) -> str:
        return bps_to_percent(item.gst_rate_bps)

    def validate_name(self, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("Enter a name.")
        return value

    def validate_unit_price(self, value):
        if value is None:
            raise serializers.ValidationError("Enter the unit price.")
        return value

    def validate_hsn_code(self, value: str) -> str:
        value = value.strip()
        if value and not HSN_RE.match(value):
            raise serializers.ValidationError("Enter a 4–8 digit HSN/SAC code.")
        return value

    def validate_unit(self, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("Enter a unit, e.g. pcs.")
        return value

    def validate_description(self, value: str) -> str:
        return value.strip()
