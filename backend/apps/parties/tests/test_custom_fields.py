"""Custom field definitions endpoint, value validation and cross-workspace checks."""

import pytest
from django.db import IntegrityError

from apps.parties.models import CustomFieldDefinition, CustomFieldValue, Party

pytestmark = pytest.mark.django_db

URL = "/api/custom-fields/"
PARTIES = "/api/parties/"


def detail(def_id) -> str:
    return f"{URL}{def_id}/"


def _party_with(client, definition, value):
    return client.post(
        PARTIES,
        {
            "type": "customer",
            "display_name": "Test Party",
            "custom_values": [{"definition_id": str(definition.id), "value_text": value}],
        },
        format="json",
    )


class TestSeededDefaults:
    def test_three_defaults_with_payment_terms_options(self, auth_client):
        response = auth_client.get(URL)
        assert response.status_code == 200
        data = response.json()["data"]
        assert [(d["label"], d["field_type"]) for d in data] == [
            ("PAN Number", "text"),
            ("Credit Limit", "number"),
            ("Payment Terms", "dropdown"),
        ]
        assert data[0]["dropdown_options"] is None
        assert data[1]["dropdown_options"] is None
        assert data[2]["dropdown_options"] == [
            "Net 7",
            "Net 15",
            "Net 30",
            "Net 45",
            "Net 60",
            "Due on receipt",
        ]


class TestDefinitionCrud:
    def test_create_update_delete(self, auth_client, workspace):
        response = auth_client.post(
            URL,
            {"label": "Region", "field_type": "dropdown", "dropdown_options": ["North", "South"]},
            format="json",
        )
        assert response.status_code == 201, response.json()
        body = response.json()["data"]
        assert body["is_required"] is False
        definition = CustomFieldDefinition.objects.get(pk=body["id"])
        assert definition.workspace == workspace

        response = auth_client.put(
            detail(body["id"]),
            {
                "label": "Sales Region",
                "field_type": "dropdown",
                "dropdown_options": ["North", "South", "West"],
                "is_required": True,
                "sort_order": 5,
            },
            format="json",
        )
        assert response.status_code == 200, response.json()
        assert response.json()["data"]["label"] == "Sales Region"
        assert response.json()["data"]["dropdown_options"] == ["North", "South", "West"]

        assert auth_client.get(detail(body["id"])).status_code == 200
        assert auth_client.delete(detail(body["id"])).status_code == 204
        assert not CustomFieldDefinition.objects.filter(pk=body["id"]).exists()

    def test_delete_cascades_to_values(self, auth_client, defs):
        pan = defs["PAN Number"]
        party_id = _party_with(auth_client, pan, "ABCPE1234F").json()["data"]["id"]
        assert CustomFieldValue.objects.filter(definition=pan).count() == 1

        assert auth_client.delete(detail(pan.id)).status_code == 204
        assert not CustomFieldValue.objects.filter(definition_id=pan.id).exists()
        assert Party.objects.filter(pk=party_id).exists()
        assert auth_client.get(f"{PARTIES}{party_id}/").json()["data"]["custom_values"] == []

    def test_blank_label_rejected(self, auth_client):
        response = auth_client.post(URL, {"label": "  ", "field_type": "text"}, format="json")
        assert response.status_code == 422
        assert "label" in response.json()["error"]["fields"]

    def test_unknown_field_type_rejected(self, auth_client):
        response = auth_client.post(URL, {"label": "Flag", "field_type": "boolean"}, format="json")
        assert response.status_code == 422
        assert "field_type" in response.json()["error"]["fields"]

    def test_field_type_db_check_constraint(self, workspace):
        with pytest.raises(IntegrityError):
            CustomFieldDefinition.objects.create(workspace=workspace, label="X", field_type="bool")

    def test_cannot_change_type_once_used(self, auth_client, defs):
        pan = defs["PAN Number"]
        _party_with(auth_client, pan, "ABCPE1234F")
        response = auth_client.put(
            detail(pan.id), {"label": "PAN Number", "field_type": "number"}, format="json"
        )
        assert response.status_code == 422
        assert "field_type" in response.json()["error"]["fields"]

    def test_can_change_type_when_unused(self, auth_client, defs):
        pan = defs["PAN Number"]
        response = auth_client.put(
            detail(pan.id),
            {"label": "PAN Number", "field_type": "date", "format": ""},
            format="json",
        )
        assert response.status_code == 200
        assert response.json()["data"]["format"] == ""

    def test_type_change_must_drop_incompatible_format(self, auth_client, defs):
        pan = defs["PAN Number"]  # format 'pan' only fits text fields
        response = auth_client.put(
            detail(pan.id), {"label": "PAN Number", "field_type": "date"}, format="json"
        )
        assert response.status_code == 422
        assert "format" in response.json()["error"]["fields"]

    def test_cannot_remove_dropdown_option_in_use(self, auth_client, defs):
        terms = defs["Payment Terms"]
        _party_with(auth_client, terms, "Net 30")
        response = auth_client.put(
            detail(terms.id),
            {"label": "Payment Terms", "field_type": "dropdown", "dropdown_options": ["Net 15"]},
            format="json",
        )
        assert response.status_code == 422
        assert "dropdown_options" in response.json()["error"]["fields"]


class TestDropdownOptionsConsistency:
    @pytest.mark.parametrize(
        "options",
        [None, [], ["A", ""], ["A", "A"], "A,B", [1, 2]],
        ids=["null", "empty", "blank-item", "duplicate", "string", "non-strings"],
    )
    def test_dropdown_requires_valid_options(self, auth_client, options):
        payload = {"label": "Region", "field_type": "dropdown"}
        if options is not None:
            payload["dropdown_options"] = options
        response = auth_client.post(URL, payload, format="json")
        assert response.status_code == 422
        assert "dropdown_options" in response.json()["error"]["fields"]

    @pytest.mark.parametrize("field_type", ["text", "number", "date"])
    def test_non_dropdown_rejects_options(self, auth_client, field_type):
        response = auth_client.post(
            URL,
            {"label": "Thing", "field_type": field_type, "dropdown_options": ["A"]},
            format="json",
        )
        assert response.status_code == 422
        assert "dropdown_options" in response.json()["error"]["fields"]

    @pytest.mark.parametrize("field_type", ["text", "number", "date"])
    def test_non_dropdown_stores_null_options(self, auth_client, field_type):
        response = auth_client.post(
            URL, {"label": "Thing", "field_type": field_type}, format="json"
        )
        assert response.status_code == 201
        assert response.json()["data"]["dropdown_options"] is None

    def test_changing_dropdown_to_text_requires_clearing_options(self, auth_client, defs):
        terms = defs["Payment Terms"]
        keep = auth_client.put(
            detail(terms.id), {"label": "Payment Terms", "field_type": "text"}, format="json"
        )
        assert keep.status_code == 422  # stored options would no longer be valid
        ok = auth_client.put(
            detail(terms.id),
            {"label": "Payment Terms", "field_type": "text", "dropdown_options": None},
            format="json",
        )
        assert ok.status_code == 200
        assert ok.json()["data"]["dropdown_options"] is None


class TestValueValidation:
    @pytest.mark.parametrize("value", ["abc", "12abc", "NaN", "Infinity", "-inf", "1e"])
    def test_invalid_number_rejected(self, auth_client, defs, value):
        definition = defs["Credit Limit"]
        response = _party_with(auth_client, definition, value)
        assert response.status_code == 422
        assert f"custom_values.{definition.id}" in response.json()["error"]["fields"]
        assert not Party.objects.exists()

    @pytest.mark.parametrize(
        ("value", "stored"),
        [
            ("50000", "50000"),
            ("1,00,000", "100000"),
            ("12.50", "12.5"),
            ("-3", "-3"),
            ("0", "0"),
            ("0.125", "0.125"),
        ],
    )
    def test_valid_plain_numbers_normalised(self, auth_client, workspace, value, stored):
        definition = CustomFieldDefinition.objects.create(
            workspace=workspace, label="Score", field_type="number"
        )
        response = _party_with(auth_client, definition, value)
        assert response.status_code == 201, response.json()
        assert response.json()["data"]["custom_values"][0]["value_text"] == stored

    @pytest.mark.parametrize("value", ["2026-02-30", "2026-13-01", "01/02/2026", "2026-1-5", "x"])
    def test_invalid_date_rejected(self, auth_client, workspace, value):
        definition = CustomFieldDefinition.objects.create(
            workspace=workspace, label="Onboarded", field_type="date"
        )
        response = _party_with(auth_client, definition, value)
        assert response.status_code == 422
        assert f"custom_values.{definition.id}" in response.json()["error"]["fields"]

    def test_valid_date_accepted(self, auth_client, workspace):
        definition = CustomFieldDefinition.objects.create(
            workspace=workspace, label="Onboarded", field_type="date"
        )
        response = _party_with(auth_client, definition, "2024-02-29")
        assert response.status_code == 201

    @pytest.mark.parametrize("value", ["Net 90", "net 30", "Net"])
    def test_invalid_dropdown_option_rejected(self, auth_client, defs, value):
        definition = defs["Payment Terms"]
        response = _party_with(auth_client, definition, value)
        assert response.status_code == 422
        assert f"custom_values.{definition.id}" in response.json()["error"]["fields"]

    def test_invalid_value_on_update_rejected(self, auth_client, defs):
        party_id = _party_with(auth_client, defs["Credit Limit"], "100").json()["data"]["id"]
        response = auth_client.put(
            f"{PARTIES}{party_id}/",
            {
                "type": "customer",
                "display_name": "Test Party",
                "custom_values": [
                    {"definition_id": str(defs["Credit Limit"].id), "value_text": "lots"}
                ],
            },
            format="json",
        )
        assert response.status_code == 422
        assert CustomFieldValue.objects.get(party_id=party_id).value_text == "100"

    def test_unknown_definition_rejected(self, auth_client):
        response = auth_client.post(
            PARTIES,
            {
                "type": "customer",
                "display_name": "X",
                "custom_values": [
                    {"definition_id": "00000000-0000-0000-0000-000000000000", "value_text": "1"}
                ],
            },
            format="json",
        )
        assert response.status_code == 422

    def test_duplicate_definition_in_payload_rejected(self, auth_client, defs):
        pan = str(defs["PAN Number"].id)
        response = auth_client.post(
            PARTIES,
            {
                "type": "customer",
                "display_name": "X",
                "custom_values": [
                    {"definition_id": pan, "value_text": "A"},
                    {"definition_id": pan, "value_text": "B"},
                ],
            },
            format="json",
        )
        assert response.status_code == 422

    def test_unique_party_definition_constraint(self, auth_client, defs, workspace):
        party_id = _party_with(auth_client, defs["PAN Number"], "ABCPE1234F").json()["data"]["id"]
        with pytest.raises(IntegrityError):
            CustomFieldValue.objects.create(
                workspace=workspace,
                party_id=party_id,
                definition=defs["PAN Number"],
                value_text="ABCPE1234G",
            )


class TestCrossWorkspace:
    def test_attaching_other_workspace_definition_on_create_is_403(self, auth_client, other_user):
        foreign = CustomFieldDefinition.objects.filter(
            workspace=other_user.profile.workspace
        ).first()
        response = _party_with(auth_client, foreign, "ABCPE1234F")
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "workspace_scope"
        assert not Party.objects.filter(display_name="Test Party").exists()

    def test_attaching_other_workspace_definition_on_update_is_403(self, auth_client, other_user):
        party_id = auth_client.post(
            PARTIES, {"type": "customer", "display_name": "Mine"}, format="json"
        ).json()["data"]["id"]
        foreign = CustomFieldDefinition.objects.filter(
            workspace=other_user.profile.workspace
        ).first()
        response = auth_client.put(
            f"{PARTIES}{party_id}/",
            {
                "type": "customer",
                "display_name": "Mine",
                "custom_values": [{"definition_id": str(foreign.id), "value_text": "x"}],
            },
            format="json",
        )
        assert response.status_code == 403
        assert not CustomFieldValue.objects.filter(party_id=party_id).exists()

    def test_service_rejects_mismatched_party_workspace(self, user, other_user, defs):
        from apps.parties.services import save_custom_values
        from invoiceflow.utils.exceptions import WorkspaceScopeError

        bobs_party = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Bob's"
        )
        with pytest.raises(WorkspaceScopeError):
            save_custom_values(bobs_party, {defs["PAN Number"].id: "X"}, user.profile.workspace)

    def test_definitions_list_is_scoped(self, auth_client, other_client):
        other_client.post(URL, {"label": "Bob Only", "field_type": "text"}, format="json")
        labels = [d["label"] for d in auth_client.get(URL).json()["data"]]
        assert "Bob Only" not in labels
        assert len(labels) == 3

    def test_cannot_read_update_or_delete_other_workspace_definition(self, auth_client, other_user):
        foreign = CustomFieldDefinition.objects.filter(
            workspace=other_user.profile.workspace
        ).first()
        assert auth_client.get(detail(foreign.id)).status_code == 403
        response = auth_client.put(
            detail(foreign.id), {"label": "Hijacked", "field_type": "text"}, format="json"
        )
        assert response.status_code == 403
        assert auth_client.delete(detail(foreign.id)).status_code == 403
        foreign.refresh_from_db()
        assert foreign.label == "PAN Number"

    def test_unauthenticated_rejected(self, api_client):
        assert api_client.get(URL).status_code == 401
