"""Give existing workspaces' seeded custom fields the formats new workspaces get.

"PAN Number" (text) -> format "pan"; "Credit Limit" (number) -> format "amount".
A definition is only updated when every value already stored for it satisfies the
format, so no existing party record becomes invalid. Definitions the user renamed,
retyped or already formatted are left alone. Reversing clears only those formats.
"""

import re
from decimal import Decimal, InvalidOperation

from django.db import migrations

# Inlined (not imported from apps.parties.validators) so this migration never changes.
PAN_RE = re.compile(r"^[A-Z]{3}[ABCFGHLJPT][A-Z]\d{4}[A-Z]$")


def _is_pan(value: str) -> bool:
    return bool(PAN_RE.match(value))


def _is_amount(value: str) -> bool:
    try:
        number = Decimal(value)
    except InvalidOperation:
        return False
    return number.is_finite() and number >= 0 and number == number.quantize(Decimal("0.01"))


TARGETS = [
    ("PAN Number", "text", "pan", _is_pan),
    ("Credit Limit", "number", "amount", _is_amount),
]


def apply_formats(apps, schema_editor):
    Definition = apps.get_model("parties", "CustomFieldDefinition")
    Value = apps.get_model("parties", "CustomFieldValue")
    for label, field_type, fmt, check in TARGETS:
        candidates = Definition.objects.filter(label=label, field_type=field_type, format="")
        for definition in candidates.iterator():
            values = Value.objects.filter(definition=definition).values_list(
                "value_text", flat=True
            )
            if all(check(v) for v in values):
                definition.format = fmt
                definition.save(update_fields=["format"])


def clear_formats(apps, schema_editor):
    Definition = apps.get_model("parties", "CustomFieldDefinition")
    for label, field_type, fmt, _check in TARGETS:
        Definition.objects.filter(label=label, field_type=field_type, format=fmt).update(format="")


class Migration(migrations.Migration):
    dependencies = [
        ("parties", "0002_party_other_type_and_field_formats"),
    ]

    operations = [
        migrations.RunPython(apply_formats, clear_formats),
    ]
