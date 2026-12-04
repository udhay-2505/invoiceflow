"""API-level validation of standard party fields and custom-field formats."""

import importlib

import pytest
from django.apps import apps as django_apps
from django.db import IntegrityError

from apps.parties.models import CustomFieldDefinition, CustomFieldValue, Party

pytestmark = pytest.mark.django_db

URL = "/api/parties/"
FIELDS_URL = "/api/custom-fields/"


def _create(client, **fields):
    return client.post(URL, {"type": "customer", "display_name": "Acme", **fields}, format="json")


def _error_fields(response) -> dict:
    assert response.status_code == 422, response.json()
    return response.json()["error"]["fields"]


class TestStandardFields:
    def test_all_valid_fields_are_normalised(self, auth_client):
        response = _create(
            auth_client,
            display_name="  Sharma Textiles  ",
            email=" Accounts@Sharma.Example ",
            phone="  +91   98765 43210 ",
            gstin="27aapfu0939f1zv",
            bank_account_number="0001 2345 6789",
        )
        assert response.status_code == 201, response.json()
        body = response.json()["data"]
        assert body["display_name"] == "Sharma Textiles"
        assert body["email"] == "accounts@sharma.example"
        assert body["phone"] == "+91 98765 43210"
        assert body["gstin"] == "27AAPFU0939F1ZV"
        assert body["bank_account_number"] == "000123456789"

    def test_optional_fields_may_be_blank(self, auth_client):
        response = _create(
            auth_client, email="", phone="", gstin="", bank_account_number="", notes=""
        )
        assert response.status_code == 201

    @pytest.mark.parametrize(
        ("field", "value"),
        [
            ("email", "not-an-email"),
            ("phone", "12345"),
            ("phone", "98765abcde"),
            ("gstin", "27AAPFU0939F1ZW"),  # bad check digit
            ("gstin", "12345"),
            ("bank_account_number", "12AB34"),
            ("bank_account_number", "12345678"),
            ("display_name", "x" * 256),
            ("company_name", "x" * 256),
            ("contact_person", "x" * 256),
            ("billing_address", "x" * 1001),
            ("notes", "x" * 5001),
        ],
    )
    def test_invalid_values_rejected_with_field_error(self, auth_client, field, value):
        assert field in _error_fields(_create(auth_client, **{field: value}))
        assert not Party.objects.exists()

    def test_several_errors_reported_together(self, auth_client):
        fields = _error_fields(
            auth_client.post(
                URL,
                {"type": "nope", "display_name": "", "email": "bad", "phone": "1"},
                format="json",
            )
        )
        assert {"type", "display_name", "email", "phone"} <= set(fields)

    def test_update_validates_too(self, auth_client):
        party_id = _create(auth_client).json()["data"]["id"]
        response = auth_client.put(
            f"{URL}{party_id}/",
            {"type": "customer", "display_name": "Acme", "gstin": "INVALID"},
            format="json",
        )
        assert "gstin" in _error_fields(response)
        assert Party.objects.get(pk=party_id).gstin == ""


class TestCustomFieldFormats:
    def test_seeded_fields_have_formats(self, defs):
        assert defs["PAN Number"].format == "pan"
        assert defs["Credit Limit"].format == "amount"
        assert defs["Payment Terms"].format == ""

    def _value(self, client, definition, value):
        return _create(
            client, custom_values=[{"definition_id": str(definition.id), "value_text": value}]
        )

    @pytest.mark.parametrize("value", ["ABCDE1234F", "ABCPE1234", "12345"])
    def test_invalid_pan_rejected(self, auth_client, defs, value):
        response = self._value(auth_client, defs["PAN Number"], value)
        assert f"custom_values.{defs['PAN Number'].id}" in _error_fields(response)

    def test_pan_stored_upper_case(self, auth_client, defs):
        response = self._value(auth_client, defs["PAN Number"], "abcpe1234f")
        assert response.json()["data"]["custom_values"][0]["value_text"] == "ABCPE1234F"
        assert response.json()["data"]["custom_values"][0]["format"] == "pan"

    @pytest.mark.parametrize("value", ["-500", "100.555", "lots", "99999999999999"])
    def test_invalid_credit_limit_rejected(self, auth_client, defs, value):
        response = self._value(auth_client, defs["Credit Limit"], value)
        assert f"custom_values.{defs['Credit Limit'].id}" in _error_fields(response)

    def test_credit_limit_accepts_indian_grouping(self, auth_client, defs):
        response = self._value(auth_client, defs["Credit Limit"], "1,50,000.50")
        assert response.json()["data"]["custom_values"][0]["value_text"] == "150000.5"

    @pytest.mark.parametrize(
        ("fmt", "field_type", "bad", "good"),
        [
            ("email", "text", "nope", "a@b.co"),
            ("phone", "text", "12", "+91 98765 43210"),
            ("gstin", "text", "27AAPFU0939F1ZW", "27AAPFU0939F1ZV"),
            ("integer", "number", "2.5", "3"),
        ],
    )
    def test_user_defined_formatted_fields(self, auth_client, fmt, field_type, bad, good):
        created = auth_client.post(
            FIELDS_URL,
            {"label": f"Field {fmt}", "field_type": field_type, "format": fmt},
            format="json",
        )
        assert created.status_code == 201, created.json()
        definition = CustomFieldDefinition.objects.get(pk=created.json()["data"]["id"])
        assert f"custom_values.{definition.id}" in _error_fields(
            self._value(auth_client, definition, bad)
        )
        assert self._value(auth_client, definition, good).status_code == 201

    def test_text_value_length_limited(self, auth_client, workspace):
        definition = CustomFieldDefinition.objects.create(
            workspace=workspace, label="Remarks", field_type="text"
        )
        response = self._value(auth_client, definition, "x" * 1001)
        assert response.status_code == 422


class TestDefinitionFormats:
    @pytest.mark.parametrize(
        ("field_type", "fmt"),
        [("text", "amount"), ("number", "pan"), ("date", "email"), ("dropdown", "integer")],
    )
    def test_incompatible_format_rejected(self, auth_client, field_type, fmt):
        payload = {"label": "X", "field_type": field_type, "format": fmt}
        if field_type == "dropdown":
            payload["dropdown_options"] = ["A"]
        assert "format" in _error_fields(auth_client.post(FIELDS_URL, payload, format="json"))

    def test_unknown_format_rejected(self, auth_client):
        response = auth_client.post(
            FIELDS_URL, {"label": "X", "field_type": "text", "format": "ssn"}, format="json"
        )
        assert "format" in _error_fields(response)

    def test_db_constraint_enforces_format_type_pairing(self, workspace):
        with pytest.raises(IntegrityError):
            CustomFieldDefinition.objects.create(
                workspace=workspace, label="X", field_type="date", format="pan"
            )

    def test_adding_format_blocked_when_existing_values_dont_match(self, auth_client, workspace):
        definition = CustomFieldDefinition.objects.create(
            workspace=workspace, label="Contact email", field_type="text"
        )
        _create(
            auth_client,
            custom_values=[{"definition_id": str(definition.id), "value_text": "not an email"}],
        )
        response = auth_client.put(
            f"{FIELDS_URL}{definition.id}/",
            {"label": "Contact email", "field_type": "text", "format": "email"},
            format="json",
        )
        assert "format" in _error_fields(response)
        definition.refresh_from_db()
        assert definition.format == ""

    def test_adding_format_allowed_when_values_match(self, auth_client, workspace):
        definition = CustomFieldDefinition.objects.create(
            workspace=workspace, label="Contact email", field_type="text"
        )
        _create(
            auth_client,
            custom_values=[{"definition_id": str(definition.id), "value_text": "a@b.co"}],
        )
        response = auth_client.put(
            f"{FIELDS_URL}{definition.id}/",
            {"label": "Contact email", "field_type": "text", "format": "email"},
            format="json",
        )
        assert response.status_code == 200
        assert response.json()["data"]["format"] == "email"

    def test_sort_order_bounds(self, auth_client):
        response = auth_client.post(
            FIELDS_URL, {"label": "X", "field_type": "text", "sort_order": -1}, format="json"
        )
        assert "sort_order" in _error_fields(response)


class TestFormatDataMigration:
    """parties.0003 applies formats to pre-existing seeded fields only when safe."""

    migration = importlib.import_module("apps.parties.migrations.0003_apply_default_field_formats")

    def _legacy_definitions(self, workspace):
        CustomFieldDefinition.objects.filter(workspace=workspace).update(format="")
        return {d.label: d for d in CustomFieldDefinition.objects.filter(workspace=workspace)}

    def test_applies_formats_when_values_conform(self, workspace):
        defs = self._legacy_definitions(workspace)
        party = Party.objects.create(workspace=workspace, type="customer", display_name="P")
        CustomFieldValue.objects.create(
            workspace=workspace, party=party, definition=defs["PAN Number"], value_text="IOIPL5431L"
        )
        self.migration.apply_formats(django_apps, None)
        formats = dict(
            CustomFieldDefinition.objects.filter(workspace=workspace).values_list("label", "format")
        )
        assert formats == {"PAN Number": "pan", "Credit Limit": "amount", "Payment Terms": ""}

    def test_skips_definitions_with_nonconforming_values(self, workspace):
        defs = self._legacy_definitions(workspace)
        party = Party.objects.create(workspace=workspace, type="customer", display_name="P")
        CustomFieldValue.objects.create(
            workspace=workspace, party=party, definition=defs["PAN Number"], value_text="unknown"
        )
        CustomFieldValue.objects.create(
            workspace=workspace, party=party, definition=defs["Credit Limit"], value_text="-5"
        )
        self.migration.apply_formats(django_apps, None)
        formats = dict(
            CustomFieldDefinition.objects.filter(workspace=workspace).values_list("label", "format")
        )
        assert formats["PAN Number"] == ""
        assert formats["Credit Limit"] == ""
        # The stored values are untouched.
        assert set(CustomFieldValue.objects.values_list("value_text", flat=True)) == {
            "unknown",
            "-5",
        }

    def test_reverse_clears_formats(self, workspace):
        self.migration.clear_formats(django_apps, None)
        assert set(
            CustomFieldDefinition.objects.filter(workspace=workspace).values_list(
                "format", flat=True
            )
        ) == {""}
