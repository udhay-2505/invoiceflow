"""Phase 10: estimates / quotes — CRUD, derived status, transitions, conversion, portal,
PDF and audit."""

from datetime import date, timedelta
from unittest import mock

import pytest
from django.core import signing

from apps.estimates import services
from apps.estimates.models import Estimate
from apps.invoices.models import Invoice, InvoiceLineItem
from apps.parties.models import Party
from apps.workspaces.models import AuditLog
from utils.status import derive_estimate_status

pytestmark = pytest.mark.django_db

URL = "/api/estimates/"
TODAY = date(2026, 12, 10)


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY):
        yield


def detail(estimate_id, suffix="") -> str:
    return f"{URL}{estimate_id}/{suffix}"


def line(**fields) -> dict:
    return {
        "description": "Website redesign",
        "quantity": "1",
        "unit_price": "50000.00",
        "tax_rate_bps": 1800,
        **fields,
    }


def create(client, party, **fields) -> dict:
    payload = {
        "party_id": str(party.id),
        # Dated a little earlier so tests can use past valid_until dates (expired).
        "estimate_date": "2026-11-25",
        "valid_until": str(TODAY + timedelta(days=30)),
        "line_items": [line()],
        **fields,
    }
    response = client.post(URL, payload, format="json")
    assert response.status_code == 201, response.json()
    return response.json()["data"]


def post(client, estimate_id, suffix):
    return client.post(detail(estimate_id, suffix))


def sent(client, party, **fields) -> dict:
    estimate = create(client, party, **fields)
    response = post(client, estimate["id"], "mark-sent/")
    assert response.status_code == 200, response.json()
    return response.json()["data"]


def portal(api_client, share_url, suffix=""):
    token = share_url.rsplit("/", 1)[1]
    return f"/api/estimate-portal/{token}/{suffix}"


class TestCreateAndRead:
    def test_create_computes_totals_and_starts_as_draft(self, auth_client, party):
        data = create(
            auth_client,
            party,
            total="1.00",  # ignored
            line_items=[line(), line(description="Hosting", quantity="12", unit_price="1000")],
            notes="Thanks",
            terms="50% upfront",
        )
        assert data["status"] == "draft"
        assert data["estimate_number"] == "EST-0001"
        assert (data["subtotal"], data["tax_amount"], data["total"]) == (
            "62000.00",
            "11160.00",
            "73160.00",
        )
        assert [row["description"] for row in data["line_items"]] == ["Website redesign", "Hosting"]
        assert (data["notes"], data["terms"], data["share_url"]) == ("Thanks", "50% upfront", None)

    def test_numbers_increment_and_can_be_overridden(self, auth_client, party):
        assert create(auth_client, party)["estimate_number"] == "EST-0001"
        assert create(auth_client, party, estimate_number="Q-77")["estimate_number"] == "Q-77"
        assert create(auth_client, party)["estimate_number"] == "EST-0002"
        preview = auth_client.get(URL + "next-number/").json()["data"]
        assert preview == {"estimate_number": "EST-0003"}

    def test_party_is_optional(self, auth_client, party):
        assert create(auth_client, party, party_id=None)["party"] is None

    @pytest.mark.parametrize(
        ("fields", "error_field"),
        [
            ({"line_items": []}, "line_items"),
            ({"line_items": [line(quantity="0")]}, "line_items.0.quantity"),
            ({"valid_until": str(TODAY - timedelta(days=1))}, "valid_until"),
            ({"estimate_date": None}, "estimate_date"),
        ],
    )
    def test_validation(self, auth_client, party, fields, error_field):
        payload = {"party_id": str(party.id), "estimate_date": str(TODAY), "line_items": [line()]}
        response = auth_client.post(URL, {**payload, **fields}, format="json")
        assert response.status_code == 422
        assert error_field in response.json()["error"]["fields"]

    def test_other_workspace_is_403(self, auth_client, other_client, party):
        estimate = create(auth_client, party)
        assert other_client.get(detail(estimate["id"])).status_code == 403
        assert (
            other_client.put(detail(estimate["id"]), {"notes": "x"}, format="json").status_code
            == 403
        )
        assert other_client.delete(detail(estimate["id"])).status_code == 403
        assert post(other_client, estimate["id"], "convert/").status_code == 403
        assert other_client.get(URL).json()["data"] == []

    def test_other_workspace_party_is_403(self, auth_client, other_user):
        theirs = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Theirs"
        )
        response = auth_client.post(
            URL,
            {"party_id": str(theirs.id), "estimate_date": str(TODAY), "line_items": [line()]},
            format="json",
        )
        assert response.status_code == 403


class TestListFilters:
    def test_status_party_search_and_dates(self, auth_client, party, user):
        other_party = Party.objects.create(
            workspace=user.profile.workspace, type="customer", display_name="Globex"
        )
        a = create(auth_client, party, estimate_date="2026-11-01", valid_until=None)
        b = sent(auth_client, other_party, estimate_number="Q-GLOBEX", estimate_date="2026-12-05")
        c = create(auth_client, party, valid_until="2026-12-01", estimate_date="2026-11-20")

        def ids(query):
            response = auth_client.get(URL + query)
            assert response.status_code == 200, response.json()
            return {row["id"] for row in response.json()["data"]}

        assert ids("") == {a["id"], b["estimate"]["id"], c["id"]}
        assert ids("?status=draft") == {a["id"]}
        assert ids("?status=sent") == {b["estimate"]["id"]}
        assert ids("?status=expired") == {c["id"]}
        assert ids(f"?party_id={other_party.id}") == {b["estimate"]["id"]}
        assert ids("?search=globex") == {b["estimate"]["id"]}
        assert ids("?date_from=2026-11-15&date_to=2026-11-30") == {c["id"]}
        assert auth_client.get(URL + "?status=bogus").status_code == 422


class TestUpdateAndDelete:
    def test_update_recomputes_and_audits(self, auth_client, party):
        estimate = create(auth_client, party)
        response = auth_client.put(
            detail(estimate["id"]),
            {"notes": "Revised", "line_items": [line(unit_price="1000.00", tax_rate_bps=0)]},
            format="json",
        )
        assert response.status_code == 200, response.json()
        data = response.json()["data"]
        assert (data["total"], data["notes"], data["estimate_number"]) == (
            "1000.00",
            "Revised",
            "EST-0001",
        )
        entry = AuditLog.objects.get(entity_id=estimate["id"], action="updated")
        assert entry.changes["total"] == {"before": "59000.00", "after": "1000.00"}
        assert "line_items" in entry.changes

    def test_editing_expired_estimate_resets_to_draft(self, auth_client, party):
        estimate = sent(auth_client, party)["estimate"]
        Estimate.objects.filter(pk=estimate["id"]).update(valid_until=date(2026, 12, 9))
        assert auth_client.get(detail(estimate["id"])).json()["data"]["status"] == "expired"
        response = auth_client.put(
            detail(estimate["id"]), {"valid_until": "2027-01-31"}, format="json"
        )
        data = response.json()["data"]
        assert (data["status"], data["share_url"]) == ("draft", None)

    def test_update_converted_is_405(self, auth_client, party):
        estimate = create(auth_client, party)
        post(auth_client, estimate["id"], "convert/")
        response = auth_client.put(detail(estimate["id"]), {"notes": "x"}, format="json")
        assert response.status_code == 405
        assert response.json()["error"]["code"] == "estimate_is_converted"

    def test_delete_accepted_is_405(self, auth_client, party):
        estimate = sent(auth_client, party)["estimate"]
        post(auth_client, estimate["id"], "mark-accepted/")
        response = auth_client.delete(detail(estimate["id"]))
        assert response.status_code == 405
        assert Estimate.objects.filter(pk=estimate["id"]).exists()

    def test_delete_draft(self, auth_client, party):
        estimate = create(auth_client, party)
        assert auth_client.delete(detail(estimate["id"])).status_code == 204
        assert not Estimate.objects.exists()


class TestTransitions:
    def test_draft_to_sent_issues_share_link(self, auth_client, party):
        body = sent(auth_client, party)
        estimate = Estimate.objects.get(pk=body["estimate"]["id"])
        assert body["estimate"]["status"] == "sent"
        assert (
            estimate.share_token and body["share_url"] == f"/estimate-portal/{estimate.share_token}"
        )
        assert estimate.sent_at is not None

    def test_sent_to_accepted_and_rejected(self, auth_client, party):
        a = sent(auth_client, party)["estimate"]
        response = post(auth_client, a["id"], "mark-accepted/")
        assert response.status_code == 200 and response.json()["data"]["status"] == "accepted"
        b = sent(auth_client, party)["estimate"]
        response = post(auth_client, b["id"], "mark-rejected/")
        assert response.status_code == 200 and response.json()["data"]["status"] == "rejected"

    @pytest.mark.parametrize(
        ("setup", "action"),
        [
            ("draft", "mark-accepted/"),
            ("draft", "mark-rejected/"),
            ("accepted", "mark-rejected/"),
            ("accepted", "mark-sent/"),
            ("rejected", "convert/"),
            ("rejected", "mark-accepted/"),
            ("expired", "mark-accepted/"),
            ("expired", "convert/"),
            ("converted", "convert/"),
            ("converted", "mark-sent/"),
        ],
    )
    def test_invalid_transitions_are_409(self, auth_client, party, setup, action):
        valid_until = "2026-12-01" if setup == "expired" else "2027-01-31"
        estimate = create(auth_client, party, valid_until=valid_until)
        if setup in ("accepted", "rejected", "expired"):
            post(auth_client, estimate["id"], "mark-sent/")
        if setup == "accepted":
            post(auth_client, estimate["id"], "mark-accepted/")
        if setup == "rejected":
            post(auth_client, estimate["id"], "mark-rejected/")
        if setup == "converted":
            post(auth_client, estimate["id"], "convert/")
        assert post(auth_client, estimate["id"], action).status_code == 409


class TestConvert:
    def test_accepted_converts_to_confirmed_invoice(self, auth_client, party, user):
        estimate = sent(
            auth_client,
            party,
            notes="Phase 1",
            line_items=[
                line(),
                line(description="Support", quantity="2.5", unit_price="999.99", discount_bps=1000),
            ],
        )["estimate"]
        post(auth_client, estimate["id"], "mark-accepted/")
        response = post(auth_client, estimate["id"], "convert/")
        assert response.status_code == 201, response.json()
        body = response.json()["data"]
        assert body["invoice_number"] == "INV-0001"

        invoice = Invoice.objects.get(pk=body["invoice_id"])
        lines = list(InvoiceLineItem.objects.filter(invoice=invoice))
        assert invoice.review_status == "confirmed"
        assert (invoice.direction, invoice.party_id, invoice.currency) == (
            "incoming",
            party.id,
            "INR",
        )
        assert invoice.invoice_date == TODAY and invoice.description == "Phase 1"
        assert invoice.total_paise == sum(line.line_total_paise for line in lines)
        assert [(line.description, str(line.quantity)) for line in lines] == [
            ("Website redesign", "1.000"),
            ("Support", "2.500"),
        ]
        assert invoice.total_paise == Estimate.objects.get(pk=estimate["id"]).total_paise

        after = auth_client.get(detail(estimate["id"])).json()["data"]
        assert after["status"] == "converted"
        assert after["converted_invoice"] == {
            "id": body["invoice_id"],
            "invoice_number": "INV-0001",
        }

    def test_draft_converts_directly(self, auth_client, party):
        estimate = create(auth_client, party)
        response = post(auth_client, estimate["id"], "convert/")
        assert response.status_code == 201
        assert Invoice.objects.get(pk=response.json()["data"]["invoice_id"]).total_paise == 5900000

    def test_converting_twice_is_409(self, auth_client, party):
        estimate = create(auth_client, party)
        post(auth_client, estimate["id"], "convert/")
        assert post(auth_client, estimate["id"], "convert/").status_code == 409
        assert Invoice.objects.count() == 1

    def test_without_party_is_422(self, auth_client, party):
        estimate = create(auth_client, party, party_id=None)
        response = post(auth_client, estimate["id"], "convert/")
        assert response.status_code == 422
        assert "party_id" in response.json()["error"]["fields"]


class TestDerivedStatus:
    def test_yesterday_is_expired_unless_final(self):
        yesterday = TODAY - timedelta(days=1)
        base = {
            "sent_at": None,
            "accepted_at": None,
            "rejected_at": None,
            "converted_invoice_id": None,
            "valid_until": yesterday,
            "today": TODAY,
        }
        assert derive_estimate_status(**base) == "expired"
        assert derive_estimate_status(**{**base, "sent_at": "x"}) == "expired"
        assert derive_estimate_status(**{**base, "accepted_at": "x"}) == "accepted"
        assert derive_estimate_status(**{**base, "rejected_at": "x"}) == "rejected"
        assert derive_estimate_status(**{**base, "converted_invoice_id": 1}) == "converted"
        assert derive_estimate_status(**{**base, "valid_until": TODAY}) == "draft"

    def test_api_reports_expired_and_keeps_accepted(self, auth_client, party):
        expired = create(auth_client, party, valid_until="2026-12-09")
        assert auth_client.get(detail(expired["id"])).json()["data"]["status"] == "expired"
        accepted = sent(auth_client, party)["estimate"]
        post(auth_client, accepted["id"], "mark-accepted/")
        Estimate.objects.filter(pk=accepted["id"]).update(valid_until=date(2026, 12, 1))
        assert auth_client.get(detail(accepted["id"])).json()["data"]["status"] == "accepted"

    def test_status_is_not_a_column(self):
        assert "status" not in {f.name for f in Estimate._meta.get_fields()}


class TestPortal:
    def test_valid_token_shows_estimate_without_internal_ids(
        self, auth_client, api_client, party, user
    ):
        body = sent(auth_client, party, notes="Hello", terms="Net 15")
        response = api_client.get(portal(api_client, body["share_url"]))
        assert response.status_code == 200
        data = response.json()["data"]
        assert data["estimate_number"] == "EST-0001" and data["status"] == "sent"
        assert data["party_name"] == party.display_name
        assert data["business"]["name"] == user.profile.workspace.name
        assert (data["total"], data["notes"], data["terms"]) == ("59000.00", "Hello", "Net 15")
        text = response.content.decode()
        for secret in (
            body["estimate"]["id"],
            str(user.profile.workspace.id),
            str(user.id),
            user.email,
        ):
            assert secret not in text
        assert "id" not in data["line_items"][0] and "item_id" not in data["line_items"][0]

    def test_invalid_expired_or_revoked_token_is_410(self, auth_client, api_client, party):
        assert api_client.get("/api/estimate-portal/garbage/").status_code == 410
        body = sent(auth_client, party)
        estimate = Estimate.objects.get(pk=body["estimate"]["id"])
        # Older than 30 days.
        with mock.patch("django.core.signing.time.time", return_value=0):
            old = signing.TimestampSigner(salt=services.PORTAL_SALT).sign(f"{estimate.id}.nonce")
        Estimate.objects.filter(pk=estimate.pk).update(share_token=old)
        assert api_client.get(f"/api/estimate-portal/{old}/").status_code == 410
        # Re-sending replaces the link: the previous one stops working.
        first = sent(auth_client, party)
        post(auth_client, first["estimate"]["id"], "mark-sent/")
        assert api_client.get(portal(api_client, first["share_url"])).status_code == 410

    def test_respond_accept(self, auth_client, api_client, party):
        body = sent(auth_client, party)
        response = api_client.post(
            portal(api_client, body["share_url"], "respond/"),
            {"action": "accept", "message": "Looks good"},
            format="json",
        )
        assert response.status_code == 200 and response.json()["data"] == {"status": "accepted"}
        assert (
            auth_client.get(detail(body["estimate"]["id"])).json()["data"]["status"] == "accepted"
        )
        entry = AuditLog.objects.get(entity_id=body["estimate"]["id"], action="accepted")
        assert entry.actor is None
        assert entry.changes == {
            "via": "portal",
            "action": "accept",
            "client_message": "Looks good",
        }

    def test_respond_reject(self, auth_client, api_client, party):
        body = sent(auth_client, party)
        response = api_client.post(
            portal(api_client, body["share_url"], "respond/"), {"action": "reject"}, format="json"
        )
        assert response.json()["data"] == {"status": "rejected"}

    def test_respond_on_converted_or_answered_is_409(self, auth_client, api_client, party):
        body = sent(auth_client, party)
        url = portal(api_client, body["share_url"], "respond/")
        post(auth_client, body["estimate"]["id"], "convert/")
        assert api_client.post(url, {"action": "accept"}, format="json").status_code == 409
        other = sent(auth_client, party)
        url = portal(api_client, other["share_url"], "respond/")
        assert api_client.post(url, {"action": "reject"}, format="json").status_code == 200
        assert api_client.post(url, {"action": "accept"}, format="json").status_code == 409

    def test_respond_validates_action(self, auth_client, api_client, party):
        body = sent(auth_client, party)
        url = portal(api_client, body["share_url"], "respond/")
        assert api_client.post(url, {"action": "maybe"}, format="json").status_code == 422


class TestPdf:
    def test_pdf_download(self, auth_client, party):
        estimate = create(auth_client, party, notes="Thanks", terms="Net 15")
        response = auth_client.get(detail(estimate["id"], "pdf/"))
        assert response.status_code == 200
        assert response["Content-Type"] == "application/pdf"
        assert 'filename="estimate-EST-0001.pdf"' in response["Content-Disposition"]
        assert response.content.startswith(b"%PDF-")


class TestAudit:
    def test_all_seven_actions_logged(self, auth_client, party):
        a = sent(auth_client, party)["estimate"]
        auth_client.put(detail(a["id"]), {"notes": "changed"}, format="json")
        post(auth_client, a["id"], "mark-accepted/")
        converted = post(auth_client, a["id"], "convert/").json()["data"]
        b = sent(auth_client, party)["estimate"]
        post(auth_client, b["id"], "mark-rejected/")
        auth_client.delete(detail(b["id"]))

        actions = set(
            AuditLog.objects.filter(entity_type="estimate").values_list("action", flat=True)
        )
        assert actions == {
            "created",
            "updated",
            "deleted",
            "sent",
            "accepted",
            "rejected",
            "converted",
        }
        convert_entry = AuditLog.objects.get(entity_id=a["id"], action="converted")
        assert convert_entry.changes["invoice_id"] == converted["invoice_id"]
        invoice_entry = AuditLog.objects.get(entity_id=converted["invoice_id"], action="created")
        assert invoice_entry.changes["source"] == "estimate"
        # The portal token never reaches the log.
        token = Estimate.objects.get(pk=a["id"]).share_token
        assert all(token not in str(e.changes) for e in AuditLog.objects.all())
