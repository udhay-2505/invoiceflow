"""Party and custom-field business logic.

Custom field values are stored as text (custom_field_values.value_text):
    text      any string, or per `format`: pan / gstin / email / phone (normalised)
    number    a finite decimal stored normalised ("50000", "12.5"); per `format`:
              amount (>= 0, <= 2 dp) or integer
    date      ISO "YYYY-MM-DD"
    dropdown  exactly one of the definition's dropdown_options
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from uuid import UUID

from django.db import transaction

from apps.parties import validators
from apps.parties.models import CustomFieldDefinition, CustomFieldValue, Party
from apps.workspaces.models import Workspace
from invoiceflow.utils.exceptions import WorkspaceScopeError

FieldType = CustomFieldDefinition.FieldType
Format = CustomFieldDefinition.Format

DEFAULT_CUSTOM_FIELDS: list[dict] = [
    {"label": "PAN Number", "field_type": FieldType.TEXT, "format": Format.PAN},
    {"label": "Credit Limit", "field_type": FieldType.NUMBER, "format": Format.AMOUNT},
    {
        "label": "Payment Terms",
        "field_type": FieldType.DROPDOWN,
        "dropdown_options": ["Net 7", "Net 15", "Net 30", "Net 45", "Net 60", "Due on receipt"],
    },
]

_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
MAX_TEXT_VALUE_LENGTH = 1000

_FORMAT_CLEANERS = {
    Format.PAN: validators.clean_pan,
    Format.GSTIN: validators.clean_gstin,
    Format.EMAIL: validators.clean_email,
    Format.PHONE: validators.clean_phone,
    Format.AMOUNT: validators.clean_amount,
    Format.INTEGER: validators.clean_integer,
}


class CustomValueError(ValueError):
    """A value doesn't fit its definition's type. The message is user-facing."""


def seed_default_custom_fields(workspace: Workspace) -> None:
    CustomFieldDefinition.objects.bulk_create(
        CustomFieldDefinition(workspace=workspace, sort_order=index, **spec)
        for index, spec in enumerate(DEFAULT_CUSTOM_FIELDS)
    )


def validate_dropdown_options(field_type: str, options: object) -> list[str] | None:
    """Dropdown needs a non-empty list of distinct non-blank strings; other types need None."""
    if field_type != FieldType.DROPDOWN:
        if options is not None:
            raise CustomValueError("Only dropdown fields can have options.")
        return None
    if not isinstance(options, list) or not options:
        raise CustomValueError("Dropdown fields need at least one option.")
    cleaned: list[str] = []
    for option in options:
        if not isinstance(option, str) or not option.strip():
            raise CustomValueError("Each option must be non-empty text.")
        if len(option.strip()) > 100:
            raise CustomValueError("Options must be 100 characters or fewer.")
        cleaned.append(option.strip())
    if len(set(cleaned)) != len(cleaned):
        raise CustomValueError("Options must be unique.")
    return cleaned


def validate_format(field_type: str, fmt: str) -> str:
    """A definition's format must be one its field type supports ('' always is)."""
    if fmt and fmt not in CustomFieldDefinition.FORMATS_BY_TYPE.get(field_type, ()):
        allowed = ", ".join(CustomFieldDefinition.FORMATS_BY_TYPE.get(field_type, ())) or "none"
        raise CustomValueError(f"Not available for {field_type} fields (allowed: {allowed}).")
    return fmt


def normalize_value(definition: CustomFieldDefinition, raw: str) -> str:
    """Validate a non-empty value against its definition and return the text to store."""
    value = raw.strip()
    try:
        if definition.format:
            return _FORMAT_CLEANERS[definition.format](value)
        if definition.field_type == FieldType.NUMBER:
            return validators.clean_number(value)
    except validators.FieldFormatError as exc:
        raise CustomValueError(str(exc)) from exc

    if definition.field_type == FieldType.DATE:
        if not _ISO_DATE.match(value):
            raise CustomValueError("Enter a date as YYYY-MM-DD.")
        try:
            date.fromisoformat(value)
        except ValueError as exc:
            raise CustomValueError("Enter a valid date.") from exc
        return value
    if definition.field_type == FieldType.DROPDOWN:
        if value not in (definition.dropdown_options or []):
            raise CustomValueError("Choose one of the listed options.")
        return value
    if len(value) > MAX_TEXT_VALUE_LENGTH:
        raise CustomValueError(f"Keep this under {MAX_TEXT_VALUE_LENGTH} characters.")
    return value


def canonical_custom_type(workspace: Workspace, custom_type: str, exclude_party_id=None) -> str:
    """Reuse an existing spelling in this workspace ("transporter" -> "Transporter")
    so filtering by custom type groups parties consistently."""
    custom_type = " ".join(custom_type.split())
    existing = (
        Party.objects.filter(workspace=workspace, type=Party.Type.OTHER)
        .filter(custom_type__iexact=custom_type)
        .exclude(pk=exclude_party_id)
        .values_list("custom_type", flat=True)
        .first()
    )
    return existing or custom_type


def resolve_definitions(
    workspace: Workspace, definition_ids: Iterable[UUID]
) -> dict[UUID, CustomFieldDefinition]:
    """Load definitions by id; any belonging to another workspace is a 403.

    Ids that don't exist at all are left out of the result for the caller to report.
    """
    found = {d.id: d for d in CustomFieldDefinition.objects.filter(id__in=set(definition_ids))}
    if any(d.workspace_id != workspace.id for d in found.values()):
        raise WorkspaceScopeError("That custom field belongs to another workspace.")
    return found


@transaction.atomic
def save_custom_values(party: Party, values: dict[UUID, str], workspace: Workspace) -> None:
    """Upsert already-validated values; an empty value removes the stored one."""
    if party.workspace_id != workspace.id:
        raise WorkspaceScopeError()
    definitions = resolve_definitions(workspace, values.keys())
    for definition_id, value_text in values.items():
        definition = definitions[definition_id]
        if definition.workspace_id != party.workspace_id:  # belt and braces
            raise WorkspaceScopeError()
        if value_text == "":
            CustomFieldValue.objects.filter(party=party, definition=definition).delete()
            continue
        CustomFieldValue.objects.update_or_create(
            party=party,
            definition=definition,
            defaults={"value_text": value_text, "workspace": workspace},
        )
