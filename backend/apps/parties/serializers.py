"""Party and custom-field serializers.

Every serializer here expects `workspace` in its context (WorkspaceScopeMixin provides it).
"""

from __future__ import annotations

from collections.abc import Callable
from uuid import UUID

from django.utils import timezone
from rest_framework import serializers

from apps.parties import services, validators
from apps.parties.models import CustomFieldDefinition, CustomFieldValue, Party


def _apply(cleaner: Callable[[str], str], value: str) -> str:
    """Run a validators.clean_* function on a non-blank value; blank stays blank."""
    if not value or not value.strip():
        return ""
    try:
        return cleaner(value)
    except validators.FieldFormatError as exc:
        raise serializers.ValidationError(str(exc)) from exc


class CustomFieldDefinitionSerializer(serializers.ModelSerializer):
    dropdown_options = serializers.JSONField(required=False, allow_null=True)

    class Meta:
        model = CustomFieldDefinition
        fields = [
            "id",
            "label",
            "field_type",
            "format",
            "dropdown_options",
            "is_required",
            "sort_order",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]
        extra_kwargs = {"sort_order": {"min_value": 0, "max_value": 10_000}}

    def validate_label(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Enter a label.")
        return value

    def validate(self, attrs: dict) -> dict:
        instance: CustomFieldDefinition | None = self.instance
        field_type = attrs.get("field_type", instance.field_type if instance else None)
        options = attrs.get("dropdown_options", instance.dropdown_options if instance else None)
        fmt = attrs.get("format", instance.format if instance else "")
        values = (
            CustomFieldValue.objects.filter(definition=instance)
            if instance is not None
            else CustomFieldValue.objects.none()
        )

        # Changing what a field *is* would strand the values parties already hold.
        if instance is not None and field_type != instance.field_type and values.exists():
            raise serializers.ValidationError(
                {"field_type": ["Can't change the type of a field that parties already use."]}
            )

        try:
            attrs["dropdown_options"] = services.validate_dropdown_options(field_type, options)
        except services.CustomValueError as exc:
            raise serializers.ValidationError({"dropdown_options": [str(exc)]}) from exc

        try:
            attrs["format"] = services.validate_format(field_type, fmt)
        except services.CustomValueError as exc:
            raise serializers.ValidationError({"format": [str(exc)]}) from exc

        if instance is None:
            return attrs

        if attrs["format"] and attrs["format"] != instance.format:
            probe = CustomFieldDefinition(field_type=field_type, format=attrs["format"])
            bad = 0
            for value_text in values.values_list("value_text", flat=True):
                try:
                    services.normalize_value(probe, value_text)
                except services.CustomValueError:
                    bad += 1
            if bad:
                raise serializers.ValidationError(
                    {
                        "format": [
                            f"{bad} existing value(s) don't match this format. "
                            "Fix them on those parties first."
                        ]
                    }
                )

        if field_type == CustomFieldDefinition.FieldType.DROPDOWN:
            if values.exclude(value_text__in=attrs["dropdown_options"]).exists():
                raise serializers.ValidationError(
                    {"dropdown_options": ["Can't remove an option that parties already use."]}
                )
        return attrs


class CustomValueInputSerializer(serializers.Serializer):
    definition_id = serializers.UUIDField()
    # Blank or null clears the stored value.
    value_text = serializers.CharField(
        allow_blank=True, allow_null=True, max_length=1000, required=False
    )


class PartySerializer(serializers.ModelSerializer):
    """Nests custom_values: write [{definition_id, value_text}], read with label and type."""

    custom_values = CustomValueInputSerializer(many=True, required=False, write_only=True)
    # Declared explicitly so input limits and messages are ours, not the column's.
    custom_type = serializers.CharField(
        max_length=100, required=False, allow_blank=True, default=None
    )
    email = serializers.CharField(max_length=255, required=False, allow_blank=True)
    phone = serializers.CharField(max_length=30, required=False, allow_blank=True)
    gstin = serializers.CharField(max_length=20, required=False, allow_blank=True)
    pan = serializers.CharField(max_length=20, required=False, allow_blank=True)
    bank_account_number = serializers.CharField(max_length=40, required=False, allow_blank=True)
    billing_address = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    notes = serializers.CharField(max_length=5000, required=False, allow_blank=True)
    # App path of the client portal while a link is active (Phase 13); null otherwise.
    portal_url = serializers.SerializerMethodField()

    class Meta:
        model = Party
        fields = [
            "id",
            "type",
            "custom_type",
            "display_name",
            "company_name",
            "contact_person",
            "email",
            "phone",
            "billing_address",
            "gstin",
            "pan",
            "bank_account_number",
            "notes",
            "is_archived",
            "reminder_opt_out",
            "reminder_opt_out_at",
            "portal_url",
            "portal_token_created_at",
            "custom_values",
            "created_at",
            "updated_at",
        ]
        read_only_fields = [
            "id",
            "reminder_opt_out_at",
            "portal_url",
            "portal_token_created_at",
            "created_at",
            "updated_at",
        ]

    def get_portal_url(self, party: Party) -> str | None:
        return f"/client-portal/{party.portal_token}" if party.portal_token else None

    def validate_display_name(self, value: str) -> str:
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Enter a display name.")
        return value

    def validate_email(self, value: str) -> str:
        return _apply(validators.clean_email, value)

    def validate_phone(self, value: str) -> str:
        return _apply(validators.clean_phone, value)

    def validate_gstin(self, value: str) -> str:
        return _apply(validators.clean_gstin, value)

    def validate_pan(self, value: str) -> str:
        return _apply(validators.clean_pan, value)

    def validate_bank_account_number(self, value: str) -> str:
        return _apply(validators.clean_bank_account, value)

    def validate_custom_values(self, entries: list[dict]) -> dict[UUID, str]:
        workspace = self.context["workspace"]
        ids = [entry["definition_id"] for entry in entries]
        if len(set(ids)) != len(ids):
            raise serializers.ValidationError("Each custom field may appear only once.")

        # Raises WorkspaceScopeError (403) if any id belongs to another workspace.
        definitions = services.resolve_definitions(workspace, ids)
        errors: dict[str, list[str]] = {}
        cleaned: dict[UUID, str] = {}
        for entry in entries:
            def_id = entry["definition_id"]
            definition = definitions.get(def_id)
            if definition is None:
                errors[str(def_id)] = ["Unknown custom field."]
                continue
            raw = (entry.get("value_text") or "").strip()
            if not raw:
                cleaned[def_id] = ""
                continue
            try:
                cleaned[def_id] = services.normalize_value(definition, raw)
            except services.CustomValueError as exc:
                errors[str(def_id)] = [str(exc)]
        if errors:
            raise serializers.ValidationError(errors)
        return cleaned

    def _validate_custom_type(self, attrs: dict) -> None:
        """'other' needs a custom_type label; every other type stores an empty one."""
        instance: Party | None = self.instance
        party_type = attrs.get("type", instance.type if instance else None)
        custom_type = attrs.get("custom_type")
        if custom_type is None:  # not sent: keep what's stored
            custom_type = instance.custom_type if instance else ""
        if party_type != Party.Type.OTHER:
            attrs["custom_type"] = ""
            return
        custom_type = " ".join(custom_type.split())
        if not custom_type:
            raise serializers.ValidationError(
                {"custom_type": ["Enter a custom party type, e.g. Transporter."]}
            )
        attrs["custom_type"] = services.canonical_custom_type(
            self.context["workspace"],
            custom_type,
            exclude_party_id=instance.pk if instance else None,
        )

    def validate(self, attrs: dict) -> dict:
        self._validate_custom_type(attrs)
        provided: dict[UUID, str] = attrs.get("custom_values", {})
        current: dict[UUID, str] = {}
        if self.instance is not None:
            current = dict(self.instance.custom_values.values_list("definition_id", "value_text"))
        final = {**current, **provided}

        required = CustomFieldDefinition.objects.filter(
            workspace=self.context["workspace"], is_required=True
        )
        missing = {str(d.id): ["This field is required."] for d in required if not final.get(d.id)}
        if missing:
            raise serializers.ValidationError({"custom_values": missing})
        return attrs

    def create(self, validated_data: dict) -> Party:
        values = validated_data.pop("custom_values", {})
        party = Party.objects.create(**validated_data)
        services.save_custom_values(party, values, self.context["workspace"])
        return party

    def update(self, instance: Party, validated_data: dict) -> Party:
        values = validated_data.pop("custom_values", {})
        opt_out = validated_data.get("reminder_opt_out")
        if opt_out is not None and opt_out != instance.reminder_opt_out:
            # Opt-out date set when reminders stop, cleared when re-subscribed.
            validated_data["reminder_opt_out_at"] = timezone.now() if opt_out else None
        party = super().update(instance, validated_data)
        services.save_custom_values(party, values, self.context["workspace"])
        return party

    def to_representation(self, instance: Party) -> dict:
        data = super().to_representation(instance)
        values = sorted(
            instance.custom_values.all(),
            key=lambda v: (v.definition.sort_order, v.definition.created_at),
        )
        data["custom_values"] = [
            {
                "id": str(v.id),
                "definition_id": str(v.definition_id),
                "label": v.definition.label,
                "field_type": v.definition.field_type,
                "format": v.definition.format,
                "value_text": v.value_text,
            }
            for v in values
        ]
        return data
