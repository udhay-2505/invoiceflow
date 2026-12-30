"""The 'other' party type with its free-text custom_type label."""

import pytest
from django.db import IntegrityError

from apps.parties.models import Party

pytestmark = pytest.mark.django_db

URL = "/api/parties/"
TYPES_URL = "/api/parties/custom-types/"


def _create(client, **fields):
    return client.post(URL, {"display_name": "Acme", **fields}, format="json")


def _names(client, query: str = "") -> list[str]:
    response = client.get(f"{URL}{query}")
    assert response.status_code == 200, response.json()
    return [p["display_name"] for p in response.json()["data"]]


class TestCreateAndEdit:
    def test_other_requires_custom_type(self, auth_client):
        for payload in ({}, {"custom_type": ""}, {"custom_type": "   "}):
            response = _create(auth_client, type="other", **payload)
            assert response.status_code == 422
            assert "custom_type" in response.json()["error"]["fields"]
        assert not Party.objects.exists()

    def test_create_other_with_custom_type(self, auth_client, workspace):
        response = _create(auth_client, type="other", custom_type="  Transporter   Agent ")
        assert response.status_code == 201, response.json()
        body = response.json()["data"]
        assert body["type"] == "other"
        assert body["custom_type"] == "Transporter Agent"  # whitespace collapsed
        party = Party.objects.get(pk=body["id"])
        assert (party.type, party.custom_type, party.workspace) == (
            "other",
            "Transporter Agent",
            workspace,
        )

    def test_custom_type_length_limit(self, auth_client):
        response = _create(auth_client, type="other", custom_type="x" * 101)
        assert "custom_type" in response.json()["error"]["fields"]

    def test_custom_type_ignored_for_standard_types(self, auth_client):
        response = _create(auth_client, type="customer", custom_type="Transporter")
        assert response.status_code == 201
        assert response.json()["data"]["custom_type"] == ""

    def test_standard_types_return_empty_custom_type(self, auth_client):
        assert _create(auth_client, type="supplier").json()["data"]["custom_type"] == ""

    def test_switching_away_from_other_clears_custom_type(self, auth_client):
        party_id = _create(auth_client, type="other", custom_type="Agent").json()["data"]["id"]
        response = auth_client.put(
            f"{URL}{party_id}/",
            {"type": "supplier", "display_name": "Acme", "custom_type": "Agent"},
            format="json",
        )
        assert response.status_code == 200
        assert response.json()["data"]["custom_type"] == ""
        assert Party.objects.get(pk=party_id).custom_type == ""

    def test_switching_to_other_requires_custom_type(self, auth_client):
        party_id = _create(auth_client, type="customer").json()["data"]["id"]
        response = auth_client.put(
            f"{URL}{party_id}/", {"type": "other", "display_name": "Acme"}, format="json"
        )
        assert "custom_type" in response.json()["error"]["fields"]
        response = auth_client.put(
            f"{URL}{party_id}/",
            {"type": "other", "display_name": "Acme", "custom_type": "Broker"},
            format="json",
        )
        assert response.json()["data"]["custom_type"] == "Broker"

    def test_update_without_custom_type_keeps_it(self, auth_client):
        party_id = _create(auth_client, type="other", custom_type="Broker").json()["data"]["id"]
        response = auth_client.put(
            f"{URL}{party_id}/",
            {"type": "other", "display_name": "Renamed", "is_archived": True},
            format="json",
        )
        assert response.status_code == 200
        assert response.json()["data"]["custom_type"] == "Broker"

    def test_rename_custom_type(self, auth_client):
        party_id = _create(auth_client, type="other", custom_type="Broker").json()["data"]["id"]
        response = auth_client.put(
            f"{URL}{party_id}/",
            {"type": "other", "display_name": "Acme", "custom_type": "Commission Agent"},
            format="json",
        )
        assert response.json()["data"]["custom_type"] == "Commission Agent"

    def test_reuses_existing_spelling_in_workspace(self, auth_client):
        _create(auth_client, display_name="First", type="other", custom_type="Transporter")
        second = _create(
            auth_client, display_name="Second", type="other", custom_type="TRANSPORTER"
        )
        assert second.json()["data"]["custom_type"] == "Transporter"

    def test_lone_party_can_change_its_own_casing(self, auth_client):
        party_id = _create(auth_client, type="other", custom_type="transporter").json()["data"][
            "id"
        ]
        response = auth_client.put(
            f"{URL}{party_id}/",
            {"type": "other", "display_name": "Acme", "custom_type": "Transporter"},
            format="json",
        )
        assert response.json()["data"]["custom_type"] == "Transporter"

    def test_db_constraints(self, workspace):
        with pytest.raises(IntegrityError):
            Party.objects.create(workspace=workspace, type="other", display_name="X")

    def test_db_constraint_rejects_custom_type_on_standard_type(self, workspace):
        with pytest.raises(IntegrityError):
            Party.objects.create(
                workspace=workspace, type="customer", custom_type="Agent", display_name="X"
            )


class TestFilteringAndSearch:
    @pytest.fixture
    def parties(self, auth_client):
        _create(auth_client, display_name="Asha Stores", type="customer")
        _create(auth_client, display_name="Bharat Steel", type="supplier")
        _create(auth_client, display_name="Chennai Traders", type="both")
        _create(auth_client, display_name="Delhi Movers", type="other", custom_type="Transporter")
        _create(
            auth_client, display_name="Eagle Logistics", type="other", custom_type="transporter"
        )
        _create(auth_client, display_name="Fair Brokers", type="other", custom_type="Broker")

    def test_type_other(self, auth_client, parties):
        assert _names(auth_client, "?type=other") == [
            "Delhi Movers",
            "Eagle Logistics",
            "Fair Brokers",
        ]

    def test_other_excluded_from_customer_and_supplier(self, auth_client, parties):
        assert _names(auth_client, "?type=customer") == ["Asha Stores", "Chennai Traders"]
        assert _names(auth_client, "?type=supplier") == ["Bharat Steel", "Chennai Traders"]

    def test_all_includes_other(self, auth_client, parties):
        assert len(_names(auth_client)) == 6

    def test_custom_type_filter_case_insensitive(self, auth_client, parties):
        expected = ["Delhi Movers", "Eagle Logistics"]
        assert _names(auth_client, "?custom_type=transporter") == expected
        assert _names(auth_client, "?type=other&custom_type=TRANSPORTER") == expected
        assert _names(auth_client, "?custom_type=Broker") == ["Fair Brokers"]
        assert _names(auth_client, "?custom_type=Nobody") == []

    def test_search_matches_custom_type(self, auth_client, parties):
        assert _names(auth_client, "?search=transp") == ["Delhi Movers", "Eagle Logistics"]
        # Name matches still work and combine with custom-type matches.
        assert _names(auth_client, "?search=broker") == ["Fair Brokers"]
        assert _names(auth_client, "?search=steel") == ["Bharat Steel"]

    def test_search_combines_with_type_filter(self, auth_client, parties):
        assert _names(auth_client, "?type=other&search=delhi") == ["Delhi Movers"]
        assert _names(auth_client, "?type=customer&search=transp") == []

    def test_archived_other_parties(self, auth_client, parties):
        party = Party.objects.get(display_name="Fair Brokers")
        auth_client.delete(f"{URL}{party.id}/")
        assert _names(auth_client, "?type=other") == ["Delhi Movers", "Eagle Logistics"]
        assert _names(auth_client, "?type=other&is_archived=true") == ["Fair Brokers"]

    def test_custom_types_endpoint(self, auth_client, parties):
        response = auth_client.get(TYPES_URL)
        assert response.status_code == 200
        assert response.json()["data"] == ["Broker", "Transporter"]

    def test_type_filter_rejects_unknown(self, auth_client):
        assert auth_client.get(f"{URL}?type=vendor").status_code == 422


class TestIsolation:
    def test_custom_types_endpoint_is_scoped(self, auth_client, other_client):
        _create(other_client, type="other", custom_type="Secret Type")
        _create(auth_client, type="other", custom_type="Mine")
        assert auth_client.get(TYPES_URL).json()["data"] == ["Mine"]
        assert other_client.get(TYPES_URL).json()["data"] == ["Secret Type"]

    def test_spelling_reuse_does_not_cross_workspaces(self, auth_client, other_client):
        _create(other_client, type="other", custom_type="TRANSPORTER")
        response = _create(auth_client, type="other", custom_type="Transporter")
        assert response.json()["data"]["custom_type"] == "Transporter"

    def test_filter_and_search_do_not_leak(self, auth_client, other_client):
        _create(other_client, display_name="Bob's Mover", type="other", custom_type="Transporter")
        assert _names(auth_client, "?type=other") == []
        assert _names(auth_client, "?custom_type=Transporter") == []
        assert _names(auth_client, "?search=Transporter") == []

    def test_cannot_edit_other_workspace_party_type(self, auth_client, other_client):
        party_id = _create(other_client, type="other", custom_type="Agent").json()["data"]["id"]
        response = auth_client.put(
            f"{URL}{party_id}/",
            {"type": "other", "display_name": "Hijack", "custom_type": "Mine"},
            format="json",
        )
        assert response.status_code == 404
        assert Party.objects.get(pk=party_id).custom_type == "Agent"

    def test_unauthenticated(self, api_client):
        assert api_client.get(TYPES_URL).status_code == 401
