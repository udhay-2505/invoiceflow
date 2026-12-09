"""Party detail: the party's confirmed invoices and payment summary."""

from datetime import date, timedelta
from unittest import mock

import pytest

from apps.parties.models import Party

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 7)


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY):
        yield


@pytest.fixture
def other_party(user):
    return Party.objects.create(
        workspace=user.profile.workspace, type="supplier", display_name="Bharat Steel"
    )


def pay(client, invoice_id, amount, **extra):
    payload = {"amount": amount, "payment_date": str(TODAY), "method": "upi", **extra}
    response = client.post(f"/api/invoices/{invoice_id}/payments/", payload, format="json")
    assert response.status_code == 201, response.json()


def party_detail(client, party_id) -> dict:
    response = client.get(f"/api/parties/{party_id}/")
    assert response.status_code == 200, response.json()
    return response.json()["data"]


class TestInvoices:
    def test_only_this_partys_confirmed_invoices(
        self, auth_client, party, other_party, make_confirmed_invoice, upload
    ):
        mine = make_confirmed_invoice(invoice_number="MINE-1")
        make_confirmed_invoice(invoice_number="THEIRS-1", party_obj=other_party)
        pending = upload().json()["data"]["invoice_id"]
        auth_client.put(f"/api/invoices/{pending}/", {"party_id": str(party.id)}, format="json")

        body = party_detail(auth_client, party.id)
        assert [i["id"] for i in body["invoices"]] == [mine["id"]]  # no other party, no pending
        assert body["payment_summary"]["invoice_count"] == 1

    def test_invoice_row_shape_and_status(self, auth_client, party, make_confirmed_invoice):
        inv = make_confirmed_invoice(
            invoice_number="INV-7",
            invoice_date="2026-11-01",
            due_date=str(TODAY - timedelta(days=2)),
            total="1000.00",
            direction="outgoing",
        )
        pay(auth_client, inv["id"], "400.00")
        row = party_detail(auth_client, party.id)["invoices"][0]
        assert row == {
            "id": inv["id"],
            "invoice_number": "INV-7",
            "invoice_date": "2026-11-01",
            "due_date": str(TODAY - timedelta(days=2)),
            "total": "1000.00",
            "direction": "outgoing",
            "payment_status": "partially_paid",
            "timing_status": "overdue",
            "display_badge": "overdue",
        }

    def test_status_matches_invoice_endpoints(self, auth_client, party, make_confirmed_invoice):
        inv = make_confirmed_invoice(total="500.00", due_date=str(TODAY - timedelta(days=1)))
        pay(auth_client, inv["id"], "500.00")
        row = party_detail(auth_client, party.id)["invoices"][0]
        detail = auth_client.get(f"/api/invoices/{inv['id']}/").json()["data"]
        assert (row["payment_status"], row["timing_status"]) == ("paid", None)
        assert (row["payment_status"], row["timing_status"]) == (
            detail["payment_status"],
            detail["timing_status"],
        )

    def test_latest_ten_by_invoice_date_desc(self, auth_client, party, make_confirmed_invoice):
        for day in range(1, 13):
            make_confirmed_invoice(invoice_number=f"N{day:02}", invoice_date=f"2026-10-{day:02}")
        make_confirmed_invoice(invoice_number="NO-DATE")
        body = party_detail(auth_client, party.id)
        numbers = [i["invoice_number"] for i in body["invoices"]]
        assert numbers == [f"N{d:02}" for d in range(12, 2, -1)]  # 12..3; undated sorts last
        assert body["payment_summary"]["invoice_count"] == 13  # totals cover every invoice

    def test_party_with_no_invoices(self, auth_client, party):
        body = party_detail(auth_client, party.id)
        assert body["invoices"] == []
        assert body["payment_summary"] == {
            "total_paid": "0.00",
            "total_outstanding": "0.00",
            "invoice_count": 0,
            "payment_count": 0,
        }


class TestPaymentSummary:
    def test_totals(self, auth_client, party, other_party, make_confirmed_invoice):
        a = make_confirmed_invoice(total="1000.00")
        b = make_confirmed_invoice(total="500.00")
        c = make_confirmed_invoice(total="200.00")
        pay(auth_client, a["id"], "300.00")
        pay(auth_client, a["id"], "200.00", payment_date="2026-12-01")
        pay(auth_client, b["id"], "500.00")
        # Overpaid by 50: outstanding floors at 0 rather than going negative.
        pay(auth_client, c["id"], "250.00", is_overpayment_confirmed=True)
        # Another party's invoice and payment never count.
        d = make_confirmed_invoice(total="999.00", party_obj=other_party)
        pay(auth_client, d["id"], "100.00")

        summary = party_detail(auth_client, party.id)["payment_summary"]
        assert summary == {
            "total_paid": "1250.00",  # 300 + 200 + 500 + 250
            "total_outstanding": "500.00",  # a: 500, b: 0, c: 0 (not -50)
            "invoice_count": 3,
            "payment_count": 4,
        }

    def test_summary_updates_after_payment_changes(
        self, auth_client, party, make_confirmed_invoice
    ):
        inv = make_confirmed_invoice(total="1000.00")
        pay(auth_client, inv["id"], "1000.00")
        assert party_detail(auth_client, party.id)["payment_summary"]["total_outstanding"] == "0.00"
        payment_id = auth_client.get(f"/api/invoices/{inv['id']}/payments/").json()["data"][
            "payments"
        ][0]["id"]
        auth_client.delete(f"/api/payments/{payment_id}/")
        summary = party_detail(auth_client, party.id)["payment_summary"]
        assert (summary["total_paid"], summary["total_outstanding"]) == ("0.00", "1000.00")


class TestScoping:
    def test_other_workspace_cannot_read_party(self, other_client, party, make_confirmed_invoice):
        make_confirmed_invoice()
        assert other_client.get(f"/api/parties/{party.id}/").status_code == 403

    def test_invoices_and_payments_scoped_to_workspace(
        self, auth_client, other_client, other_user, party, make_confirmed_invoice
    ):
        """Even rows wrongly pointing at this party from another workspace aren't counted."""
        from apps.invoices.models import Invoice

        theirs_party = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Theirs"
        )
        theirs = make_confirmed_invoice(client=other_client, party_obj=theirs_party, total="700")
        pay(other_client, theirs["id"], "700.00")
        # Simulate a cross-workspace link (the app forbids it; the query must still be safe).
        Invoice.objects.filter(pk=theirs["id"]).update(party=party)

        mine = make_confirmed_invoice(total="100.00")
        body = party_detail(auth_client, party.id)
        assert [i["id"] for i in body["invoices"]] == [mine["id"]]
        assert body["payment_summary"] == {
            "total_paid": "0.00",
            "total_outstanding": "100.00",
            "invoice_count": 1,
            "payment_count": 0,
        }


class TestResponses:
    def test_update_response_keeps_activity(self, auth_client, party, make_confirmed_invoice):
        """The frontend caches the PUT response as the detail; it must not drop these."""
        make_confirmed_invoice()
        response = auth_client.put(
            f"/api/parties/{party.id}/",
            {"type": "customer", "display_name": "Renamed"},
            format="json",
        )
        body = response.json()["data"]
        assert len(body["invoices"]) == 1
        assert body["payment_summary"]["invoice_count"] == 1

    def test_list_stays_lean(self, auth_client, party):
        row = auth_client.get("/api/parties/").json()["data"][0]
        assert "invoices" not in row and "payment_summary" not in row

    def test_create_response_has_empty_activity(self, auth_client):
        body = auth_client.post(
            "/api/parties/", {"type": "customer", "display_name": "New Co"}, format="json"
        ).json()["data"]
        assert body["invoices"] == [] and body["payment_summary"]["invoice_count"] == 0


class TestArchivedInvoicesExcluded:
    def test_archived_invoice_not_in_list_or_totals(
        self, auth_client, make_confirmed_invoice, party
    ):
        active = make_confirmed_invoice(invoice_number="ACTIVE-1", total="1000.00")
        archived = make_confirmed_invoice(invoice_number="OLD-1", total="500.00")
        pay(auth_client, active["id"], "200.00")
        pay(auth_client, archived["id"], "100.00")
        assert auth_client.post(f"/api/invoices/{archived['id']}/archive/").status_code == 200

        body = party_detail(auth_client, party.id)
        assert [i["invoice_number"] for i in body["invoices"]] == ["ACTIVE-1"]
        assert body["payment_summary"] == {
            "total_paid": "200.00",
            "total_outstanding": "800.00",
            "invoice_count": 1,
            "payment_count": 1,
        }

        auth_client.post(f"/api/invoices/{archived['id']}/unarchive/")
        body = party_detail(auth_client, party.id)
        assert body["payment_summary"]["invoice_count"] == 2
        assert body["payment_summary"]["total_paid"] == "300.00"
