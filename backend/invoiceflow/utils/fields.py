"""Shared DRF fields for money: amounts travel as decimal strings, live as integer paise."""

from __future__ import annotations

import re

from rest_framework import serializers

from utils.money import from_paise, to_paise

# Plain decimal only: no exponents ("1e5"), underscores or bare ".5".
DECIMAL_RE = re.compile(r"^-?\d+(\.\d+)?$")
AMOUNT_MAX_INTEGER_DIGITS = 13


def paise_to_str(paise: int | None) -> str | None:
    """Integer paise -> "1234.50" (None stays None)."""
    return None if paise is None else str(from_paise(paise))


class AmountField(serializers.Field):
    """Decimal string in rupees -> integer paise (round half up). Blank/null -> None.

    A plain Field (not CharField) so string validators never run on the converted int.
    """

    MAX_INPUT_LENGTH = 30

    def __init__(self, *, positive: bool = False, allow_negative: bool = False, **kwargs):
        self.positive = positive
        self.allow_negative = allow_negative  # e.g. an overdrawn bank balance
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
        if paise < 0 and not self.allow_negative:
            raise serializers.ValidationError("Amount can't be negative.")
        if self.positive and paise == 0:
            raise serializers.ValidationError("Amount must be greater than zero.")
        if abs(paise) >= 10 ** (AMOUNT_MAX_INTEGER_DIGITS + 2):
            raise serializers.ValidationError("This amount is too large.")
        return paise
