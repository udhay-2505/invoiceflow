"""Workspace settings (Phase 11). PUT has partial semantics: send any subset of fields."""

from __future__ import annotations

import re
from zoneinfo import available_timezones

from django.conf import settings
from rest_framework import serializers

from apps.parties.validators import (
    FieldFormatError,
    clean_email,
    clean_gstin,
    clean_pan,
    clean_phone,
)
from apps.workspaces.email import email_configured
from apps.workspaces.models import RecurringCashItem, Workspace, WorkspaceTaxRate
from invoiceflow.utils.fields import AmountField, paise_to_str
from services import razorpay_service
from utils.dates import today_in_tz

PREFIX_RE = re.compile(r"^[A-Za-z0-9-]{1,10}$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
PINCODE_RE = re.compile(r"^\d{6}$")
WEBSITE_RE = re.compile(r"^(https?://)?[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+(:\d+)?(/\S*)?$")
COUNTERS = ("next_invoice_number", "next_bill_number", "next_estimate_number")
COUNTER_LABELS = {
    "next_invoice_number": "invoice",
    "next_bill_number": "bill",
    "next_estimate_number": "estimate",
}

LETTERHEAD_FIELDS = [
    "letterhead_tagline",
    "letterhead_address",
    "letterhead_phone",
    "letterhead_email",
    "letterhead_website",
    "letterhead_color",
    "letterhead_footer",
]
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
IFSC_RE = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")

BANK_FIELDS = [
    "bank_account_name",
    "bank_account_number",
    "bank_account_type",
    "bank_ifsc",
    "bank_address",
]
# Free text whose line breaks matter: each line is tidied, the breaks kept.
MULTILINE_FIELDS = ("letterhead_address", "bank_address", "terms_and_conditions")
TERMS_MAX_LENGTH = 3000
TERMS_MAX_LINES = 20

SETTINGS_FIELDS = [
    "name",
    "legal_name",
    "gstin",
    "pan",
    "timezone",
    "address_line1",
    "address_line2",
    "city",
    "state",
    "pincode",
    "country",
    "phone",
    "email",
    "website",
    "invoice_prefix",
    "bill_prefix",
    "est_prefix",
    "next_invoice_number",
    "next_bill_number",
    "next_estimate_number",
    "default_currency",
    "default_payment_terms_days",
    "default_tax_rate_bps",
    "reminder_window_days",
    *LETTERHEAD_FIELDS,
    *BANK_FIELDS,
    "terms_and_conditions",
]

LOGO_URL = "/api/workspace/logo/serve/"


def logo_url(workspace: Workspace) -> str | None:
    """Authenticated logo URL, versioned so browsers refetch after a change."""
    if not workspace.logo:
        return None
    return f"{LOGO_URL}?v={int(workspace.updated_at.timestamp())}"


def settings_snapshot(workspace: Workspace) -> dict:
    """Every settings field (for audit diffs)."""
    return {field: getattr(workspace, field) for field in SETTINGS_FIELDS}


def _format(clean, value: str) -> str:
    try:
        return clean(value)
    except FieldFormatError as exc:
        raise serializers.ValidationError(str(exc)) from exc


class WorkspaceSettingsSerializer(serializers.ModelSerializer):
    logo_url = serializers.SerializerMethodField()
    # Read-only: True when emails would really be sent (not just printed to the terminal).
    email_configured = serializers.SerializerMethodField()
    # Online payments (Phase 14): server-side flag + the PUBLIC key id, masked. Never secrets.
    razorpay_enabled = serializers.SerializerMethodField()
    razorpay_key_id_masked = serializers.SerializerMethodField()
    next_invoice_number = serializers.IntegerField(min_value=1, required=False)
    next_bill_number = serializers.IntegerField(min_value=1, required=False)
    next_estimate_number = serializers.IntegerField(min_value=1, required=False)
    default_payment_terms_days = serializers.IntegerField(
        min_value=0, max_value=365, required=False, allow_null=True
    )
    default_tax_rate_bps = serializers.IntegerField(min_value=0, max_value=10000, required=False)
    reminder_window_days = serializers.IntegerField(min_value=1, max_value=365, required=False)

    class Meta:
        model = Workspace
        fields = [
            "id",
            *SETTINGS_FIELDS,
            "logo_url",
            "email_configured",
            "razorpay_enabled",
            "razorpay_key_id_masked",
        ]
        read_only_fields = [
            "id",
            "logo_url",
            "email_configured",
            "razorpay_enabled",
            "razorpay_key_id_masked",
        ]
        extra_kwargs = {
            field: {"required": False, "allow_blank": True}
            for field in (
                "legal_name",
                "gstin",
                "pan",
                "address_line1",
                "address_line2",
                "city",
                "state",
                "pincode",
                "country",
                "phone",
                "email",
                "website",
                "letterhead_tagline",
                "letterhead_address",
                "letterhead_phone",
                "letterhead_email",
                "letterhead_website",
                "letterhead_footer",
                *BANK_FIELDS,
                "terms_and_conditions",
            )
        } | {"name": {"required": False}, "letterhead_color": {"required": False}}

    def get_logo_url(self, workspace: Workspace) -> str | None:
        return logo_url(workspace)

    def get_email_configured(self, workspace: Workspace) -> bool:
        return email_configured()

    def get_razorpay_enabled(self, workspace: Workspace) -> bool:
        return razorpay_service.is_enabled()

    def get_razorpay_key_id_masked(self, workspace: Workspace) -> str | None:
        if not razorpay_service.is_enabled():
            return None
        return razorpay_service.mask_key_id(settings.RAZORPAY_KEY_ID)

    # --- field validation --------------------------------------------------------------

    def validate(self, attrs: dict) -> dict:
        for field, value in list(attrs.items()):
            if isinstance(value, str):
                if field in MULTILINE_FIELDS:  # tidy each line, keep the breaks
                    lines = (" ".join(line.split()) for line in value.strip().splitlines())
                    attrs[field] = "\n".join(line for line in lines if line)
                elif field in ("website", "letterhead_website"):
                    attrs[field] = value.strip()
                else:
                    attrs[field] = " ".join(value.split())
        return self._validate_all(attrs)

    def _changed(self, attrs: dict, field: str) -> bool:
        return field in attrs and attrs[field] != getattr(self.instance, field)

    def _validate_all(self, attrs: dict) -> dict:
        ws: Workspace = self.instance
        errors: dict[str, list[str]] = {}

        def check(field, fn):
            if field in attrs and attrs[field]:
                try:
                    attrs[field] = fn(attrs[field])
                except serializers.ValidationError as exc:
                    errors[field] = list(exc.detail)

        if "name" in attrs and not attrs["name"]:
            errors["name"] = ["Enter the company name."]
        # GSTIN / PAN: validated when changed, so an older stored value never blocks saving
        # unrelated fields.
        if self._changed(attrs, "gstin"):
            check("gstin", lambda v: _format(clean_gstin, v))
        if self._changed(attrs, "pan"):
            check("pan", lambda v: _format(clean_pan, v))
        check("email", lambda v: _format(clean_email, v))
        check("phone", lambda v: _format(clean_phone, v))
        if attrs.get("website") and not WEBSITE_RE.match(attrs["website"]):
            errors["website"] = ["Enter a website such as https://example.com."]
        check("letterhead_phone", lambda v: _format(clean_phone, v))
        if "letterhead_color" in attrs:
            if COLOR_RE.match(attrs["letterhead_color"]):
                attrs["letterhead_color"] = attrs["letterhead_color"].lower()
            else:
                errors["letterhead_color"] = ["Use a hex color such as #1a56db."]
        if "letterhead_address" in attrs and attrs["letterhead_address"].count("\n") >= 6:
            errors["letterhead_address"] = ["Keep the address to 6 lines."]
        if "bank_account_number" in attrs:
            attrs["bank_account_number"] = attrs["bank_account_number"].replace(" ", "")
        if attrs.get("bank_ifsc"):
            attrs["bank_ifsc"] = attrs["bank_ifsc"].upper()
            if not IFSC_RE.match(attrs["bank_ifsc"]):
                errors["bank_ifsc"] = ["Enter an 11-character IFSC, e.g. HDFC0001234."]
        if "bank_address" in attrs and attrs["bank_address"].count("\n") >= 6:
            errors["bank_address"] = ["Keep the bank address to 6 lines."]
        terms = attrs.get("terms_and_conditions")
        if terms and len(terms) > TERMS_MAX_LENGTH:
            errors["terms_and_conditions"] = [f"Keep it under {TERMS_MAX_LENGTH} characters."]
        elif terms and terms.count("\n") >= TERMS_MAX_LINES:
            errors["terms_and_conditions"] = [f"Keep it to {TERMS_MAX_LINES} lines."]
        if "timezone" in attrs and attrs["timezone"] not in available_timezones():
            errors["timezone"] = ["Unknown timezone."]
        for prefix in ("invoice_prefix", "bill_prefix", "est_prefix"):
            if prefix in attrs and not PREFIX_RE.match(attrs[prefix]):
                errors[prefix] = ["Use 1–10 letters, digits or hyphens, e.g. INV-."]
        if "default_currency" in attrs:
            attrs["default_currency"] = attrs["default_currency"].upper()
            if not CURRENCY_RE.match(attrs["default_currency"]):
                errors["default_currency"] = ["Use a 3-letter ISO currency code, e.g. INR."]

        country = attrs.get("country", ws.country)
        pincode = attrs.get("pincode", ws.pincode)
        if (
            ("pincode" in attrs or "country" in attrs)
            and pincode
            and country.strip().upper() in ("IN", "INDIA")
            and not PINCODE_RE.match(pincode)
        ):
            errors["pincode"] = ["An Indian pincode has 6 digits."]

        # Number sequences only move forward: going back could reissue an existing number.
        for counter in COUNTERS:
            if counter in attrs and attrs[counter] < getattr(ws, counter):
                errors[counter] = [
                    f"Cannot decrease the next {COUNTER_LABELS[counter]} number "
                    f"(currently {getattr(ws, counter)}); numbers already issued would repeat."
                ]

        if self._changed(attrs, "default_tax_rate_bps"):
            rates = WorkspaceTaxRate.objects.filter(
                workspace=ws, is_active=True, rate_bps=attrs["default_tax_rate_bps"]
            )
            if not rates.exists():
                errors["default_tax_rate_bps"] = [
                    "Choose one of the workspace's active tax rates (add it on the Tax Rates tab)."
                ]
        if errors:
            raise serializers.ValidationError(errors)
        return attrs


class TaxRateSerializer(serializers.ModelSerializer):
    rate_bps = serializers.IntegerField(min_value=0, max_value=10000)

    class Meta:
        model = WorkspaceTaxRate
        fields = ["id", "name", "rate_bps", "is_default", "is_active", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {"is_default": {"required": False}, "is_active": {"required": False}}

    def validate_name(self, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("Enter a name, e.g. GST 18%.")
        return value

    def validate_is_default(self, value: bool) -> bool:
        if value is False and self.instance is not None and self.instance.is_default:
            raise serializers.ValidationError(
                "Make another rate the default instead (there's always one default)."
            )
        return value


# --- Cash flow forecast settings (Phase 17B) ---------------------------------------------


class OpeningBalanceSerializer(serializers.Serializer):
    """POST /api/workspace/opening-balance/: the bank balance at the end of as_of_date."""

    balance = AmountField(required=True, allow_null=False, allow_negative=True)
    as_of_date = serializers.DateField(required=False)

    def validate_as_of_date(self, value):
        if value > today_in_tz(self.context["workspace"].timezone):
            raise serializers.ValidationError("The as-of date can't be in the future.")
        return value


def opening_balance_payload(workspace) -> dict:
    updated = workspace.opening_cash_balance_updated_at
    return {
        "balance_paise": workspace.opening_cash_balance_paise,
        "balance": paise_to_str(workspace.opening_cash_balance_paise),
        "updated_at": updated.isoformat() if updated else None,
    }


class RecurringCashItemSerializer(serializers.ModelSerializer):
    amount = AmountField(source="amount_paise", positive=True, required=True, allow_null=False)
    day_of_month = serializers.IntegerField(
        min_value=1, max_value=28, required=False, allow_null=True
    )

    class Meta:
        model = RecurringCashItem
        fields = [
            "id",
            "label",
            "amount",
            "amount_paise",
            "direction",
            "frequency",
            "day_of_month",
            "is_active",
            "created_at",
        ]
        read_only_fields = ["id", "amount_paise", "created_at"]
        extra_kwargs = {"is_active": {"required": False}}

    def validate_label(self, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise serializers.ValidationError("Enter a label, e.g. Office Rent.")
        return value

    def validate(self, attrs):
        def current(name):
            if name in attrs:
                return attrs[name]
            return getattr(self.instance, name) if self.instance is not None else None

        frequency = current("frequency")
        if frequency != RecurringCashItem.Frequency.WEEKLY and current("day_of_month") is None:
            raise serializers.ValidationError(
                {"day_of_month": ["Choose the day of the month it falls on (1–28)."]}
            )
        return attrs
