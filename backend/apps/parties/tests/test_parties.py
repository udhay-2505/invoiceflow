"""Party CRUD, custom values, filters, pagination and workspace isolation."""

import pytest

from apps.parties.models import CustomFieldValue, Party

pytestmark = pytest.mark.django_db

URL = "/api/parties/"


def detail(party_id) -> str:
    return f"{URL}{party_id}/"


def _create(client, **fields):
    payload = {"type": "customer", "display_name": "Sharma Textiles", **fields}
    return client.post(URL, payload, format="json")


def _values_by_label(body: dict) -> dict[str, str]:
    return {v["label"]: v["value_text"] for v in body["custom_values"]}


class TestCrud:
    def test_full_lifecycle_with_custom_values(self, auth_client, defs, workspace):
        # Create with standard fields and all three custom field types.
        response = _create(
            auth_client,
            type="both",
            company_name="Sharma Textiles Pvt Ltd",
            contact_person="R. Sharma",
            email="accounts@sharma.example",
            phone="+91 98765 43210",
            billing_address="12 MG Road, Pune",
            gstin="27aapfu0939f1zv",
            bank_account_number="000123456789",
            notes="Prefers UPI",
            custom_values=[
                {"definition_id": str(defs["PAN Number"].id), "value_text": "AAPFU0939F"},
                {"definition_id": str(defs["Credit Limit"].id), "value_text": "50,000.00"},
                {"definition_id": str(defs["Payment Terms"].id), "value_text": "Net 30"},
            ],
        )
        assert response.status_code == 201, response.json()
        body = response.json()["data"]
        party_id = body["id"]
        assert body["type"] == "both"
        assert body["gstin"] == "27AAPFU0939F1ZV"  # normalised to upper case
        assert body["is_archived"] is False
        assert _values_by_label(body) == {
            "PAN Number": "AAPFU0939F",
            "Credit Limit": "50000",  # normalised number
            "Payment Terms": "Net 30",
        }
        # Nested values come back in definition order with their type.
        assert [v["label"] for v in body["custom_values"]] == [
            "PAN Number",
            "Credit Limit",
            "Payment Terms",
        ]
        assert body["custom_values"][1]["field_type"] == "number"
        assert Party.objects.get(pk=party_id).workspace == workspace
        assert CustomFieldValue.objects.filter(party_id=party_id, workspace=workspace).count() == 3

        # Retrieve.
        response = auth_client.get(detail(party_id))
        assert response.status_code == 200
        assert response.json()["data"]["display_name"] == "Sharma Textiles"

        # Update: change a standard field, change one value, clear another, leave one alone.
        response = auth_client.put(
            detail(party_id),
            {
                "type": "customer",
                "display_name": "Sharma Textiles (Pune)",
                "custom_values": [
                    {"definition_id": str(defs["Credit Limit"].id), "value_text": "75000"},
                    {"definition_id": str(defs["Payment Terms"].id), "value_text": ""},
                ],
            },
            format="json",
        )
        assert response.status_code == 200, response.json()
        body = response.json()["data"]
        assert body["display_name"] == "Sharma Textiles (Pune)"
        assert body["type"] == "customer"
        assert body["company_name"] == "Sharma Textiles Pvt Ltd"  # untouched
        assert _values_by_label(body) == {"PAN Number": "AAPFU0939F", "Credit Limit": "75000"}

        # Archive (default DELETE).
        assert auth_client.delete(detail(party_id)).status_code == 204
        party = Party.objects.get(pk=party_id)
        assert party.is_archived is True
        assert auth_client.get(detail(party_id)).json()["data"]["is_archived"] is True

        # Unarchive via PUT.
        response = auth_client.put(
            detail(party_id),
            {"type": "customer", "display_name": "Sharma Textiles (Pune)", "is_archived": False},
            format="json",
        )
        assert response.json()["data"]["is_archived"] is False

        # Hard delete removes the party and its values.
        assert auth_client.delete(f"{detail(party_id)}?hard=true").status_code == 204
        assert not Party.objects.filter(pk=party_id).exists()
        assert not CustomFieldValue.objects.filter(party_id=party_id).exists()
        assert auth_client.get(detail(party_id)).status_code == 404

    def test_create_minimal(self, auth_client):
        response = _create(auth_client)
        assert response.status_code == 201
        assert response.json()["data"]["custom_values"] == []

    @pytest.mark.parametrize(
        ("payload", "field"),
        [
            ({"type": "customer"}, "display_name"),
            ({"type": "customer", "display_name": "   "}, "display_name"),
            ({"display_name": "X"}, "type"),
            ({"type": "vendor", "display_name": "X"}, "type"),
            ({"type": "customer", "display_name": "X", "email": "not-an-email"}, "email"),
            ({"type": "customer", "display_name": "X", "gstin": "12345"}, "gstin"),
        ],
    )
    def test_invalid_standard_fields(self, auth_client, payload, field):
        response = auth_client.post(URL, payload, format="json")
        assert response.status_code == 422
        assert field in response.json()["error"]["fields"]

    def test_unauthenticated_rejected(self, api_client):
        assert api_client.get(URL).status_code == 401
        assert api_client.post(URL, {}, format="json").status_code == 401


class TestRequiredCustomFields:
    def test_create_requires_required_fields(self, auth_client, defs):
        pan = defs["PAN Number"]
        pan.is_required = True
        pan.save()

        response = _create(auth_client)
        assert response.status_code == 422
        assert f"custom_values.{pan.id}" in response.json()["error"]["fields"]

        blank = _create(
            auth_client, custom_values=[{"definition_id": str(pan.id), "value_text": "  "}]
        )
        assert blank.status_code == 422

        ok = _create(
            auth_client, custom_values=[{"definition_id": str(pan.id), "value_text": "ABCPE1234F"}]
        )
        assert ok.status_code == 201

    def test_update_keeps_existing_required_value(self, auth_client, defs):
        pan = defs["PAN Number"]
        party_id = _create(
            auth_client, custom_values=[{"definition_id": str(pan.id), "value_text": "ABCPE1234F"}]
        ).json()["data"]["id"]
        pan.is_required = True
        pan.save()

        # Omitting it keeps the stored value, so the update is valid.
        response = auth_client.put(
            detail(party_id), {"type": "customer", "display_name": "Renamed"}, format="json"
        )
        assert response.status_code == 200

        # Clearing it is not allowed.
        response = auth_client.put(
            detail(party_id),
            {
                "type": "customer",
                "display_name": "Renamed",
                "custom_values": [{"definition_id": str(pan.id), "value_text": ""}],
            },
            format="json",
        )
        assert response.status_code == 422


class TestFilters:
    @pytest.fixture
    def parties(self, auth_client):
        specs = [
            ("customer", "Asha Stores", False),
            ("supplier", "Bharat Steel", False),
            ("both", "Chennai Traders", False),
            ("customer", "Delta Retail", True),
            ("supplier", "Eastern Paper", True),
        ]
        for party_type, name, archived in specs:
            party_id = _create(auth_client, type=party_type, display_name=name).json()["data"]["id"]
            if archived:
                auth_client.delete(detail(party_id))

    def _names(self, client, query=""):
        response = client.get(f"{URL}{query}")
        assert response.status_code == 200, response.json()
        return [p["display_name"] for p in response.json()["data"]]

    def test_default_lists_active_only(self, auth_client, parties):
        assert self._names(auth_client) == ["Asha Stores", "Bharat Steel", "Chennai Traders"]

    def test_is_archived_filter(self, auth_client, parties):
        assert self._names(auth_client, "?is_archived=true") == ["Delta Retail", "Eastern Paper"]
        assert self._names(auth_client, "?is_archived=false") == [
            "Asha Stores",
            "Bharat Steel",
            "Chennai Traders",
        ]

    def test_is_archived_rejects_garbage(self, auth_client, parties):
        response = auth_client.get(f"{URL}?is_archived=maybe")
        assert response.status_code == 422

    def test_type_filter_includes_both(self, auth_client, parties):
        assert self._names(auth_client, "?type=customer") == ["Asha Stores", "Chennai Traders"]
        assert self._names(auth_client, "?type=supplier") == ["Bharat Steel", "Chennai Traders"]
        assert self._names(auth_client, "?type=both") == ["Chennai Traders"]
        assert self._names(auth_client, "?type=customer&is_archived=true") == ["Delta Retail"]

    def test_type_filter_rejects_garbage(self, auth_client, parties):
        assert auth_client.get(f"{URL}?type=vendor").status_code == 422

    def test_search_by_display_name(self, auth_client, parties):
        assert self._names(auth_client, "?search=steel") == ["Bharat Steel"]
        assert self._names(auth_client, "?search=TRA") == ["Chennai Traders"]
        assert self._names(auth_client, "?search=nothing") == []

    def test_sort(self, auth_client, parties):
        assert self._names(auth_client, "?sort=-display_name") == [
            "Chennai Traders",
            "Bharat Steel",
            "Asha Stores",
        ]
        assert auth_client.get(f"{URL}?sort=password").status_code == 422

    def test_pagination_shape(self, auth_client, parties):
        response = auth_client.get(f"{URL}?page_size=2&page=2")
        body = response.json()
        assert body["meta"] == {"total": 3, "page": 2, "page_size": 2}
        assert [p["display_name"] for p in body["data"]] == ["Chennai Traders"]


class TestWorkspaceIsolation:
    @pytest.fixture
    def bobs_party(self, other_client):
        return _create(other_client, display_name="Bob's Secret Supplier").json()["data"]

    def test_list_excludes_other_workspace(self, auth_client, bobs_party):
        _create(auth_client, display_name="Mine")
        names = [p["display_name"] for p in auth_client.get(URL).json()["data"]]
        assert names == ["Mine"]
        archived = auth_client.get(f"{URL}?is_archived=true").json()["data"]
        assert archived == []

    def test_cannot_read_other_workspace_party(self, auth_client, bobs_party):
        assert auth_client.get(detail(bobs_party["id"])).status_code == 403

    def test_cannot_update_other_workspace_party(self, auth_client, bobs_party):
        response = auth_client.put(
            detail(bobs_party["id"]),
            {"type": "customer", "display_name": "Hijacked"},
            format="json",
        )
        assert response.status_code == 403
        assert Party.objects.get(pk=bobs_party["id"]).display_name == "Bob's Secret Supplier"

    def test_cannot_archive_or_delete_other_workspace_party(self, auth_client, bobs_party):
        assert auth_client.delete(detail(bobs_party["id"])).status_code == 403
        assert auth_client.delete(f"{detail(bobs_party['id'])}?hard=true").status_code == 403
        party = Party.objects.get(pk=bobs_party["id"])
        assert party.is_archived is False

    def test_search_does_not_leak(self, auth_client, bobs_party):
        assert auth_client.get(f"{URL}?search=Secret").json()["data"] == []


class TestCrossWorkspaceIs403:
    def test_party_and_custom_field_in_other_workspace(self, auth_client, other_client, party):
        from apps.parties.models import CustomFieldDefinition

        assert other_client.get(f"/api/parties/{party.id}/").status_code == 403
        response = other_client.get(f"/api/parties/{party.id}/")
        assert response.json()["error"]["code"] == "workspace_scope"
        definition = CustomFieldDefinition.objects.filter(workspace=party.workspace).first()
        assert other_client.get(f"/api/custom-fields/{definition.id}/").status_code == 403
        # Unknown or malformed ids are still 404, and the owner still gets 200.
        assert (
            other_client.get("/api/parties/00000000-0000-0000-0000-000000000000/").status_code
            == 404
        )
        assert other_client.get("/api/parties/not-a-uuid/").status_code == 404
        assert auth_client.get(f"/api/parties/{party.id}/").status_code == 200
