"""Run AI extraction for a pending invoice, validate the result and pre-fill the invoice.

Flow (POST /api/invoices/{id}/extract/):
  1. extract the invoice's first document with the configured ExtractionService
  2. validation pass: date/amount/currency checks lower confidence or add notes, and the
     extracted party name/GSTIN is matched against the workspace's parties
  3. save (create or update) the invoice's ExtractionRecord
  4. patch invoice fields whose confidence is high or medium, never overwriting a value
     the user set themselves
  5. duplicate check on the resulting invoice (warn only)

Validation notes are returned to the client but not stored.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import CharField, F, Q, Value
from django.db.models.functions import Length

from apps.extraction.models import ExtractionRecord
from apps.invoices.models import Invoice
from apps.invoices.services import find_duplicates
from apps.parties.models import Party
from apps.workspaces.models import Workspace
from invoiceflow.utils.exceptions import Conflict, StoredFileMissing
from services.extraction import EXTRACTION_FIELDS, error_message, get_extraction_service
from services.storage import get_storage_backend
from utils.money import to_paise

PATCH_CONFIDENCE = {"high", "medium"}
AMOUNT_FIELDS = {
    "subtotal": "subtotal_paise",
    "discount": "discount_paise",
    "tax_amount": "tax_amount_paise",
    "total": "total_paise",
}
PLAIN_DECIMAL_RE = re.compile(r"^-?\d+(\.\d+)?$")
CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")  # strptime alone accepts "2026-1-5"
MIN_CONTAINS_LENGTH = 3  # don't fuzzy-match on very short names


# --- field helpers -----------------------------------------------------------------


def normalize_fields(fields: dict | None) -> dict[str, dict]:
    """Every extraction field present as {"value": str | None, "confidence": str}."""
    fields = fields or {}
    out = {}
    for name in EXTRACTION_FIELDS:
        entry = fields.get(name) or {}
        value = entry.get("value")
        confidence = entry.get("confidence")
        out[name] = {
            "value": value if isinstance(value, str) and value.strip() else None,
            "confidence": confidence if confidence in {"high", "medium", "low"} else "low",
        }
    return out


def parse_date(value: str | None) -> date | None:
    if not value or not ISO_DATE_RE.match(value.strip()):
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        return None


# Currency markers the model sometimes leaves on an amount despite the prompt: "₹1,50,000",
# "Rs. 1,50,000/-", "INR 1500". Removed before parsing; anything else still fails.
_CURRENCY_MARKERS_RE = re.compile(r"^(?:₹|rs\.?|inr)\s*|\s*(?:/-|inr)$", re.IGNORECASE)


def parse_amount(value: str | None) -> Decimal | None:
    """A plain decimal amount, or None if unparseable. Allows digit-grouping commas in
    Western or Indian style (1,50,000.00), spaces, and a leading ₹ / Rs. / INR or a trailing
    "/-" or INR."""
    if not value:
        return None
    text = value.strip()
    for _ in range(2):  # a prefix and a suffix
        text = _CURRENCY_MARKERS_RE.sub("", text).strip()
    text = text.replace(",", "").replace(" ", "")
    if not PLAIN_DECIMAL_RE.match(text):
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


# --- party matching ----------------------------------------------------------------


def match_party(workspace: Workspace, name: str | None, gstin: str | None = None):
    """Best matching party id in the workspace, or None.

    Order: same GSTIN; exact name (display or company, case-insensitive); otherwise a
    case-insensitive "contains" match in either direction, used only when it is unique.
    Active parties are preferred over archived ones.
    """
    parties = Party.objects.filter(workspace=workspace).order_by("is_archived", "display_name")

    gstin = (gstin or "").strip().upper()
    if gstin:
        by_gstin = parties.filter(gstin=gstin).values_list("id", flat=True).first()
        if by_gstin:
            return by_gstin

    name = " ".join((name or "").split())
    if len(name) < 2:
        return None
    exact = parties.filter(Q(display_name__iexact=name) | Q(company_name__iexact=name))
    exact_id = exact.values_list("id", flat=True).first()
    if exact_id:
        return exact_id
    if len(name) < MIN_CONTAINS_LENGTH:
        return None

    # Extracted name inside a party name ("Sharma" -> "Sharma Textiles"), or a party
    # name inside the extracted one ("Sharma Textiles Pvt Ltd" -> "Sharma Textiles").
    extracted = Value(name, output_field=CharField())
    candidates = (
        parties.annotate(
            extracted=extracted,
            display_len=Length("display_name"),
            company_len=Length("company_name"),
        )
        .filter(
            Q(display_name__icontains=name)
            | Q(company_name__icontains=name)
            | Q(display_len__gte=MIN_CONTAINS_LENGTH, extracted__icontains=F("display_name"))
            | Q(company_len__gte=MIN_CONTAINS_LENGTH, extracted__icontains=F("company_name"))
        )
        .values_list("id", "is_archived")
        .distinct()
    )
    rows = list(candidates[:5])
    active = [pid for pid, archived in rows if not archived]
    if len(active) == 1:
        return active[0]
    if not active and len(rows) == 1:
        return rows[0][0]
    return None  # none, or ambiguous: let the user choose


# --- validation pass ---------------------------------------------------------------


@dataclass
class Validation:
    matched_party_id: str | None
    currency_mismatch: bool
    due_date_before_invoice_date: bool
    notes: list[dict]

    def as_dict(self) -> dict:
        return {
            "matched_party_id": self.matched_party_id,
            "currency_mismatch": self.currency_mismatch,
            "due_date_before_invoice_date": self.due_date_before_invoice_date,
            "notes": self.notes,
        }


def validate_fields(fields: dict, workspace: Workspace) -> tuple[dict[str, dict], Validation]:
    """Check extracted values; returns (fields with adjusted confidence, validation)."""
    fields = copy.deepcopy(normalize_fields(fields))
    notes: list[dict] = []

    def flag(name: str, code: str, message: str, lower: bool = True) -> None:
        if lower:
            fields[name]["confidence"] = "low"
        notes.append({"field": name, "code": code, "message": message})

    # Dates must be YYYY-MM-DD.
    parsed_dates = {}
    for name in ("invoice_date", "due_date"):
        value = fields[name]["value"]
        parsed_dates[name] = parse_date(value)
        if value and parsed_dates[name] is None:
            flag(name, "invalid_date", f"'{value}' isn't a valid YYYY-MM-DD date.")

    due_before = bool(
        parsed_dates["invoice_date"]
        and parsed_dates["due_date"]
        and parsed_dates["due_date"] < parsed_dates["invoice_date"]
    )
    if due_before:
        # Lowered so it isn't auto-applied: the invoice can't hold due < invoice date.
        flag("due_date", "due_date_before_invoice_date", "Due date is before invoice date.")

    # Amounts must be plain non-negative decimals; the total must be positive.
    for name in AMOUNT_FIELDS:
        value = fields[name]["value"]
        if not value:
            continue
        amount = parse_amount(value)
        if amount is None:
            flag(name, "invalid_amount", f"'{value}' isn't a valid amount.")
        elif amount < 0:
            flag(name, "negative_amount", "Amount can't be negative.")
        elif name == "total" and amount == 0:
            flag(name, "zero_total", "The total must be greater than zero.")

    # Currency: a 3-letter code; note when it differs from the workspace's base currency.
    currency_mismatch = False
    currency = fields["currency"]["value"]
    if currency:
        code = currency.strip().upper()
        fields["currency"]["value"] = code
        if not CURRENCY_RE.match(code):
            flag("currency", "invalid_currency", f"'{currency}' isn't a 3-letter currency code.")
        elif code != workspace.default_currency:
            currency_mismatch = True
            flag(
                "currency",
                "currency_mismatch",
                f"Currency {code} differs from workspace currency {workspace.default_currency}.",
                lower=False,
            )

    number = fields["invoice_number"]["value"]
    if number and len(number.strip()) > 100:
        flag("invoice_number", "too_long", "Invoice number is longer than 100 characters.")

    matched = match_party(workspace, fields["party_name"]["value"], fields["party_gstin"]["value"])
    return fields, Validation(
        matched_party_id=str(matched) if matched else None,
        currency_mismatch=currency_mismatch,
        due_date_before_invoice_date=due_before,
        notes=notes,
    )


# --- patching the invoice ----------------------------------------------------------


def _to_invoice_value(name: str, value: str):
    """Convert an extracted value to the invoice field's type; None if it can't be."""
    if name in ("invoice_date", "due_date"):
        return parse_date(value)
    if name in AMOUNT_FIELDS:
        amount = parse_amount(value)
        if amount is None or amount < 0:
            return None
        try:
            paise = to_paise(amount)
        except ValueError:
            return None
        return paise if (name != "total" or paise > 0) else None
    if name == "currency":
        code = value.strip().upper()
        return code if CURRENCY_RE.match(code) else None
    if name == "invoice_number":
        number = value.strip()
        return number if 0 < len(number) <= 100 else None
    return None


INVOICE_ATTRS = {
    "invoice_number": "invoice_number",
    "invoice_date": "invoice_date",
    "due_date": "due_date",
    "currency": "currency",
    **AMOUNT_FIELDS,
}
# Values a field holds before anyone sets it (NOT NULL columns have defaults).
UNSET_DEFAULTS = {"discount_paise": 0, "tax_amount_paise": 0, "currency": "INR"}


def _is_unset_or_from_extraction(
    invoice: Invoice, name: str, previous_fields: dict[str, dict]
) -> bool:
    """True when the field may be (re)filled from extraction: empty / still at its default,
    or holding exactly what a previous extraction put there (i.e. the user didn't edit it).
    """
    attr = INVOICE_ATTRS[name]
    current = getattr(invoice, attr)
    if current in (None, ""):
        return True
    if attr in UNSET_DEFAULTS and current == UNSET_DEFAULTS[attr]:
        return True
    previous = (previous_fields.get(name) or {}).get("value")
    return bool(previous) and _to_invoice_value(name, previous) == current


def apply_to_invoice(
    invoice: Invoice,
    fields: dict[str, dict],
    validation: Validation,
    previous_fields: dict[str, dict],
) -> list[str]:
    """Fill invoice fields from high/medium-confidence values. Returns changed fields."""
    changed: list[str] = []
    for name, attr in INVOICE_ATTRS.items():
        field = fields[name]
        if field["confidence"] not in PATCH_CONFIDENCE or not field["value"]:
            continue
        value = _to_invoice_value(name, field["value"])
        if value is None or not _is_unset_or_from_extraction(invoice, name, previous_fields):
            continue
        if getattr(invoice, attr) != value:
            setattr(invoice, attr, value)
            changed.append(attr)

    # Due date can't end up before the invoice date (e.g. user-set invoice date).
    if invoice.invoice_date and invoice.due_date and invoice.due_date < invoice.invoice_date:
        if "due_date" in changed:
            invoice.due_date = None
            changed.remove("due_date")

    if (
        invoice.party_id is None
        and validation.matched_party_id
        and fields["party_name"]["confidence"] in PATCH_CONFIDENCE
    ):
        invoice.party_id = validation.matched_party_id
        changed.append("party")
    return changed


def duplicate_check(invoice: Invoice) -> dict:
    duplicates = find_duplicates(invoice)
    return {
        "is_duplicate": bool(duplicates),
        "matching_invoice_id": str(duplicates[0]) if duplicates else None,
    }


# --- entry points ------------------------------------------------------------------


@dataclass
class ExtractionOutcome:
    record: ExtractionRecord
    invoice: Invoice
    fields: dict[str, dict]
    validation: dict


def run_extraction(invoice: Invoice, workspace: Workspace) -> ExtractionOutcome:
    """Extract, validate, record and pre-fill a pending invoice (see module docstring)."""
    if invoice.is_confirmed:
        raise Conflict("This invoice is already confirmed; extraction only runs during review.")
    document = invoice.documents.order_by("created_at").first()
    if document is None:
        raise Conflict("This invoice has no document to extract from.")

    # The slow model call happens outside any transaction or row lock.
    service = get_extraction_service()
    path = get_storage_backend().local_path(document.storage_key)
    if not path.is_file():
        raise StoredFileMissing()
    result = service.extract(str(path), document.mime_type)

    raw_fields = {
        name: {"value": fv.value, "confidence": fv.confidence} for name, fv in result.fields.items()
    }
    fields, validation = validate_fields(raw_fields, workspace)

    with transaction.atomic():
        invoice = Invoice.objects.select_for_update().get(pk=invoice.pk, workspace=workspace)
        if invoice.is_confirmed:  # confirmed while the model was running
            raise Conflict("This invoice was confirmed while extraction was running.")
        previous = ExtractionRecord.objects.filter(invoice=invoice).first()
        previous_fields = normalize_fields(previous.extracted_fields) if previous else {}
        record, _created = ExtractionRecord.objects.update_or_create(
            invoice=invoice,
            defaults={
                "workspace": workspace,
                "document": document,
                "status": result.status,
                "model_used": service.model_name,
                "extracted_fields": fields if result.fields else {},
                "raw_response": result.raw_response,
                "error_code": (result.error_code or "unknown") if result.status == "failed" else "",
            },
        )
        changed = apply_to_invoice(invoice, fields, validation, previous_fields)
        if changed:
            invoice.save()

    data = validation.as_dict()
    data["duplicate_check"] = duplicate_check(invoice)
    return ExtractionOutcome(record=record, invoice=invoice, fields=fields, validation=data)


def stored_extraction(invoice: Invoice, workspace: Workspace) -> ExtractionOutcome | None:
    """The saved extraction with a fresh validation pass (no re-extraction, no patching)."""
    record = ExtractionRecord.objects.filter(invoice=invoice).first()
    if record is None:
        return None
    fields, validation = validate_fields(record.extracted_fields, workspace)
    data = validation.as_dict()
    data["duplicate_check"] = duplicate_check(invoice)
    return ExtractionOutcome(record=record, invoice=invoice, fields=fields, validation=data)


def extraction_payload(outcome: ExtractionOutcome) -> dict:
    record = outcome.record
    return {
        "status": record.status,
        "fields": outcome.fields,
        "validation": outcome.validation,
        "model_used": record.model_used,
        # {code, message} when the extraction failed, else null.
        "error": (
            {
                "code": record.error_code or "unknown",
                "message": error_message(record.error_code or "unknown"),
            }
            if record.status == ExtractionRecord.Status.FAILED
            else None
        ),
        "extracted_at": record.updated_at.isoformat(),
        "user_confirmed_at": (
            record.user_confirmed_at.isoformat() if record.user_confirmed_at else None
        ),
    }
