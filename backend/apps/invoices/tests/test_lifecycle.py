"""Invoice lifecycle: archive, unarchive, list filtering and the extended delete rules."""

import pytest

from apps.documents.models import Document
from apps.extraction.models import ExtractionRecord
from apps.invoices.models import Invoice
from apps.payments.models import Payment

pytestmark = pytest.mark.django_db

URL = "/api/invoices/"


def archive(client, invoice_id):
    return client.post(f"{URL}{invoice_id}/archive/")


def unarchive(client, invoice_id):
    return client.post(f"{URL}{invoice_id}/unarchive/")


def pay(client, invoice_id, amount="100.00"):
    response = client.post(
        f"{URL}{invoice_id}/payments/",
        {"amount": amount, "payment_date": "2026-12-01", "method": "upi"},
        format="json",
    )
    assert response.status_code == 201, response.json()
    return response.json()["data"]["payment"]["id"]


def listed_ids(client, query="") -> list[str]:
    response = client.get(URL + query)
    assert response.status_code == 200, response.json()
    return [row["id"] for row in response.json()["data"]]


def stored_files(upload_dir) -> list:
    return [p for p in upload_dir.rglob("*") if p.is_file()]


@pytest.fixture
def confirmed(make_confirmed_invoice):
    return make_confirmed_invoice(invoice_number="INV-1")


class TestArchive:
    def test_archive_confirmed(self, auth_client, confirmed):
        response = archive(auth_client, confirmed["id"])
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["is_archived"] is True
        assert body["review_status"] == "confirmed"
        assert Invoice.objects.get(pk=confirmed["id"]).is_archived is True

    def test_archive_pending_review_is_409(self, auth_client, upload):
        pending = upload().json()["data"]["invoice_id"]
        response = archive(auth_client, pending)
        assert response.status_code == 409
        assert Invoice.objects.get(pk=pending).is_archived is False

    def test_archive_already_archived_is_409(self, auth_client, confirmed):
        archive(auth_client, confirmed["id"])
        response = archive(auth_client, confirmed["id"])
        assert response.status_code == 409
        assert response.json()["error"]["message"] == "Invoice is already archived"

    def test_archive_invoice_with_payments_is_allowed(self, auth_client, confirmed):
        pay(auth_client, confirmed["id"])
        assert archive(auth_client, confirmed["id"]).status_code == 200

    def test_unarchive(self, auth_client, confirmed):
        archive(auth_client, confirmed["id"])
        response = unarchive(auth_client, confirmed["id"])
        assert response.status_code == 200
        assert response.json()["data"]["is_archived"] is False
        assert Invoice.objects.get(pk=confirmed["id"]).is_archived is False

    def test_unarchive_non_archived_is_409(self, auth_client, confirmed, upload):
        assert unarchive(auth_client, confirmed["id"]).status_code == 409
        pending = upload().json()["data"]["invoice_id"]
        assert unarchive(auth_client, pending).status_code == 409

    def test_new_invoices_are_not_archived(self, auth_client, upload):
        pending = upload().json()["data"]["invoice_id"]
        assert auth_client.get(f"{URL}{pending}/").json()["data"]["is_archived"] is False


class TestListing:
    def test_archived_excluded_by_default(self, auth_client, make_confirmed_invoice):
        active = make_confirmed_invoice(invoice_number="A")
        hidden = make_confirmed_invoice(invoice_number="H")
        archive(auth_client, hidden["id"])
        assert listed_ids(auth_client) == [active["id"]]
        assert listed_ids(auth_client, "?archived=false") == [active["id"]]

    def test_archived_true_returns_only_archived_confirmed(
        self, auth_client, make_confirmed_invoice, upload
    ):
        make_confirmed_invoice(invoice_number="A")
        hidden = make_confirmed_invoice(invoice_number="H")
        archive(auth_client, hidden["id"])
        upload()  # a pending invoice never appears in either view
        assert listed_ids(auth_client, "?archived=true") == [hidden["id"]]

    def test_archived_filter_combines_with_others(self, auth_client, make_confirmed_invoice):
        a = make_confirmed_invoice(invoice_number="X-1", direction="outgoing")
        b = make_confirmed_invoice(invoice_number="Y-1")
        for inv in (a, b):
            archive(auth_client, inv["id"])
        assert listed_ids(auth_client, "?archived=true&direction=outgoing") == [a["id"]]
        assert listed_ids(auth_client, "?archived=true&search=Y-") == [b["id"]]

    def test_list_rows_include_is_archived(self, auth_client, confirmed):
        row = auth_client.get(URL).json()["data"][0]
        assert row["is_archived"] is False
        archive(auth_client, confirmed["id"])
        row = auth_client.get(URL + "?archived=true").json()["data"][0]
        assert row["is_archived"] is True

    def test_detail_works_for_archived(self, auth_client, confirmed):
        archive(auth_client, confirmed["id"])
        response = auth_client.get(f"{URL}{confirmed['id']}/")
        assert response.status_code == 200
        assert response.json()["data"]["is_archived"] is True

    def test_bad_archived_value_is_422(self, auth_client):
        assert auth_client.get(URL + "?archived=maybe").status_code == 422


class TestDelete:
    def test_confirmed_without_payments_deleted_with_documents(
        self, auth_client, confirmed, upload_dir
    ):
        assert len(stored_files(upload_dir)) == 1
        response = auth_client.delete(f"{URL}{confirmed['id']}/")
        assert response.status_code == 200
        assert response.json()["data"] == {"id": confirmed["id"], "deleted_documents": 1}
        assert not Invoice.objects.filter(pk=confirmed["id"]).exists()
        assert not Document.objects.exists()
        assert stored_files(upload_dir) == []

    def test_confirmed_with_payments_is_409(self, auth_client, confirmed, upload_dir):
        pay(auth_client, confirmed["id"])
        response = auth_client.delete(f"{URL}{confirmed['id']}/")
        assert response.status_code == 409
        assert response.json()["error"]["message"] == (
            "Cannot delete an invoice that has recorded payments. Archive it instead."
        )
        assert Invoice.objects.filter(pk=confirmed["id"]).exists()
        assert Payment.objects.count() == 1
        assert len(stored_files(upload_dir)) == 1

    def test_archived_without_payments_deleted(self, auth_client, confirmed, upload_dir):
        archive(auth_client, confirmed["id"])
        assert auth_client.delete(f"{URL}{confirmed['id']}/").status_code == 200
        assert not Invoice.objects.filter(pk=confirmed["id"]).exists()
        assert stored_files(upload_dir) == []

    def test_archived_with_payments_is_409(self, auth_client, confirmed):
        pay(auth_client, confirmed["id"])
        archive(auth_client, confirmed["id"])
        assert auth_client.delete(f"{URL}{confirmed['id']}/").status_code == 409
        assert Invoice.objects.filter(pk=confirmed["id"]).exists()

    def test_payments_deleted_then_invoice_deletable(self, auth_client, confirmed):
        payment_id = pay(auth_client, confirmed["id"])
        auth_client.delete(f"/api/payments/{payment_id}/")
        assert auth_client.delete(f"{URL}{confirmed['id']}/").status_code == 200

    def test_pending_still_deletable(self, auth_client, upload):
        pending = upload().json()["data"]["invoice_id"]
        assert auth_client.delete(f"{URL}{pending}/").status_code == 200

    def test_delete_removes_extraction_record(self, auth_client, confirmed, user):
        invoice = Invoice.objects.get(pk=confirmed["id"])
        ExtractionRecord.objects.create(
            workspace=user.profile.workspace,
            invoice=invoice,
            document=invoice.documents.first(),
            status="failed",
            model_used="stub",
        )
        auth_client.delete(f"{URL}{confirmed['id']}/")
        assert not ExtractionRecord.objects.exists()


class TestArchivedIsReadOnlyForPayments:
    def test_cannot_add_edit_or_delete_payments_while_archived(self, auth_client, confirmed):
        payment_id = pay(auth_client, confirmed["id"])
        archive(auth_client, confirmed["id"])
        add = auth_client.post(
            f"{URL}{confirmed['id']}/payments/",
            {"amount": "5.00", "payment_date": "2026-12-01", "method": "cash"},
            format="json",
        )
        assert add.status_code == 409
        edit = auth_client.put(f"/api/payments/{payment_id}/", {"notes": "x"}, format="json")
        assert edit.status_code == 409
        assert auth_client.delete(f"/api/payments/{payment_id}/").status_code == 409
        assert Payment.objects.count() == 1
        # Reading still works.
        assert auth_client.get(f"{URL}{confirmed['id']}/payments/").status_code == 200

    def test_unarchive_restores_payment_changes(self, auth_client, confirmed):
        archive(auth_client, confirmed["id"])
        unarchive(auth_client, confirmed["id"])
        pay(auth_client, confirmed["id"])


class TestIsolation:
    def test_other_workspace_cannot_archive_unarchive_or_delete(
        self, auth_client, other_client, confirmed
    ):
        assert archive(other_client, confirmed["id"]).status_code == 403
        archive(auth_client, confirmed["id"])
        assert unarchive(other_client, confirmed["id"]).status_code == 403
        assert other_client.delete(f"{URL}{confirmed['id']}/").status_code == 403
        invoice = Invoice.objects.get(pk=confirmed["id"])
        assert invoice.is_archived is True

    def test_archived_list_is_scoped(self, auth_client, other_client, confirmed):
        archive(auth_client, confirmed["id"])
        assert listed_ids(other_client, "?archived=true") == []

    def test_unauthenticated(self, api_client, confirmed):
        assert archive(api_client, confirmed["id"]).status_code == 401
        assert unarchive(api_client, confirmed["id"]).status_code == 401
