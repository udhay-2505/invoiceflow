"""Items catalog API: money conversion, scoping, soft delete, audit."""

import pytest

from apps.items.models import Item
from apps.workspaces.models import AuditLog

pytestmark = pytest.mark.django_db

URL = "/api/items/"


def detail(item_id) -> str:
    return f"{URL}{item_id}/"


def create(client, **fields):
    payload = {"name": "Web design", "unit_price": "50000.00", **fields}
    response = client.post(URL, payload, format="json")
    assert response.status_code == 201, response.json()
    return response.json()["data"]


class TestCreate:
    def test_paise_and_decimal_conversion(self, auth_client, user):
        data = create(
            auth_client,
            unit_price="1234.5",
            hsn_code="998314",
            gst_rate_bps=1800,
            unit="hr",
            description="  Hourly rate  ",
        )
        assert data["unit_price"] == "1234.50"
        assert data["gst_rate_bps"] == 1800 and data["gst_rate_percent"] == "18.00"
        assert (data["unit"], data["description"], data["is_active"]) == ("hr", "Hourly rate", True)
        item = Item.objects.get(pk=data["id"])
        assert item.unit_price_paise == 123450
        assert item.workspace_id == user.profile.workspace.id

    def test_defaults(self, auth_client):
        data = create(auth_client)
        assert (data["unit"], data["gst_rate_bps"], data["hsn_code"]) == ("pcs", 0, "")

    @pytest.mark.parametrize(
        ("fields", "error_field"),
        [
            ({"name": "  "}, "name"),
            ({"unit_price": "-1"}, "unit_price"),
            ({"unit_price": ""}, "unit_price"),
            ({"unit_price": 12.5}, "unit_price"),  # floats are rejected
            ({"hsn_code": "12AB"}, "hsn_code"),
            ({"hsn_code": "123"}, "hsn_code"),
            ({"gst_rate_bps": 10001}, "gst_rate_bps"),
            ({"gst_rate_bps": -1}, "gst_rate_bps"),
        ],
    )
    def test_validation(self, auth_client, fields, error_field):
        payload = {"name": "Web design", "unit_price": "100.00", **fields}
        response = auth_client.post(URL, payload, format="json")
        assert response.status_code == 422
        assert error_field in response.json()["error"]["fields"]


class TestListAndScoping:
    def test_only_workspace_items(self, auth_client, other_client):
        create(auth_client, name="Mine")
        create(other_client, name="Theirs")
        names = [i["name"] for i in auth_client.get(URL).json()["data"]]
        assert names == ["Mine"]

    def test_search_by_name_or_hsn(self, auth_client):
        create(auth_client, name="Logo design", hsn_code="998391")
        create(auth_client, name="Hosting", hsn_code="998315")
        assert [i["name"] for i in auth_client.get(URL + "?search=logo").json()["data"]] == [
            "Logo design"
        ]
        assert [i["name"] for i in auth_client.get(URL + "?search=998315").json()["data"]] == [
            "Hosting"
        ]

    def test_other_workspace_item_is_403(self, auth_client, other_client):
        theirs = create(other_client, name="Theirs")
        assert auth_client.get(detail(theirs["id"])).status_code == 403
        response = auth_client.put(detail(theirs["id"]), {"name": "Mine now"}, format="json")
        assert response.status_code == 403
        assert auth_client.delete(detail(theirs["id"])).status_code == 403
        assert Item.objects.get(pk=theirs["id"]).name == "Theirs"


class TestUpdateAndSoftDelete:
    def test_update_is_partial(self, auth_client):
        item = create(auth_client, gst_rate_bps=500)
        response = auth_client.put(detail(item["id"]), {"unit_price": "750.00"}, format="json")
        assert response.status_code == 200
        data = response.json()["data"]
        assert (data["unit_price"], data["gst_rate_bps"], data["name"]) == (
            "750.00",
            500,
            "Web design",
        )

    def test_soft_delete_hides_from_list(self, auth_client):
        item = create(auth_client)
        assert auth_client.delete(detail(item["id"])).status_code == 204
        assert Item.objects.get(pk=item["id"]).is_active is False
        assert auth_client.get(URL).json()["data"] == []
        everything = auth_client.get(URL + "?include_inactive=true").json()["data"]
        assert [i["id"] for i in everything] == [item["id"]]
        # Still retrievable, and can be restored.
        assert auth_client.get(detail(item["id"])).status_code == 200
        auth_client.put(detail(item["id"]), {"is_active": True}, format="json")
        assert [i["id"] for i in auth_client.get(URL).json()["data"]] == [item["id"]]

    def test_unauthenticated(self, api_client):
        assert api_client.get(URL).status_code == 401


class TestAudit:
    def test_create_update_delete_logged(self, auth_client):
        item = create(auth_client, unit_price="100.00")
        auth_client.put(detail(item["id"]), {"unit_price": "120.00"}, format="json")
        auth_client.put(detail(item["id"]), {"unit_price": "120.00"}, format="json")  # no-op
        auth_client.delete(detail(item["id"]))
        auth_client.delete(detail(item["id"]))  # already removed: not logged again

        entries = AuditLog.objects.filter(entity_type="item", entity_id=item["id"]).order_by(
            "created_at"
        )
        assert [e.action for e in entries] == ["created", "updated", "deleted"]
        assert entries[0].changes["unit_price"] == "100.00"
        assert entries[1].changes == {"unit_price": {"before": "100.00", "after": "120.00"}}
