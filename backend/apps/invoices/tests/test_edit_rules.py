"""PUT /api/invoices/{id}/ guards: overpayment by lowering the total (409), archived
invoices are read-only (405), and another workspace's invoice is 403 on every endpoint."""

import uuid

import pytest

from apps.invoices.models import Invoice
from apps.workspaces.models import AuditLog

pytestmark = pytest.mark.django_db

URL = "/api/invoices/"


def detail(invoice_id) -> str:
    return f"{URL}{invoice_id}/"


def pay(client, invoice_id, amount):
    response = client.post(
        f"{detail(invoice_id)}payments/",
        {"amount": amount, "payment_date": "2026-12-01", "method": "upi"},
        format="json",
    )
    assert response.status_code == 201, response.json()


@pytest.fixture
def paid_600(auth_client, make_confirmed_invoice):
    """A confirmed invoice for 1,000.00 with 600.00 paid."""
    invoice = make_confirmed_invoice()
    pay(auth_client, invoice["id"], "600.00")
    return invoice


class TestTotalBelowAmountPaid:
    def test_without_confirmation_is_409_and_nothing_changes(self, auth_client, paid_600):
        response = auth_client.put(
            detail(paid_600["id"]), {"total": "500.00", "description": "x"}, format="json"
        )
        assert response.status_code == 409
        body = response.json()
        assert body["error"]["code"] == "overpayment_would_result"
        assert body["requires_overpayment_confirmation"] is True
        assert body["total_paid_paise"] == 60000
        assert body["new_total_paise"] == 50000
        invoice = Invoice.objects.get(pk=paid_600["id"])
        assert (invoice.total_paise, invoice.description) == (100000, "")  # whole edit refused

    def test_with_confirmation_is_200(self, auth_client, paid_600):
        response = auth_client.put(
            detail(paid_600["id"]),
            {"total": "500.00", "is_overpayment_confirmed": True},
            format="json",
        )
        assert response.status_code == 200, response.json()
        data = response.json()["data"]
        assert data["total"] == "500.00"
        assert data["payment_status"] == "paid"
        assert data["overpaid"] == "100.00"
        entry = AuditLog.objects.get(entity_id=paid_600["id"], action="updated")
        assert entry.changes["overpayment_confirmed"] is True
        assert entry.changes["total"] == {"before": "1000.00", "after": "500.00"}

    def test_total_still_covering_payments_needs_no_confirmation(self, auth_client, paid_600):
        for total in ("600.00", "800.00", "2000.00"):
            response = auth_client.put(detail(paid_600["id"]), {"total": total}, format="json")
            assert response.status_code == 200, response.json()

    def test_other_edits_on_an_overpaid_invoice_need_no_confirmation(self, auth_client, paid_600):
        auth_client.put(
            detail(paid_600["id"]),
            {"total": "500.00", "is_overpayment_confirmed": True},
            format="json",
        )
        response = auth_client.put(detail(paid_600["id"]), {"description": "x"}, format="json")
        assert response.status_code == 200
        # Raising the total (less overpaid) doesn't need it either; lowering it further does.
        assert (
            auth_client.put(detail(paid_600["id"]), {"total": "550.00"}, format="json").status_code
            == 200
        )
        assert (
            auth_client.put(detail(paid_600["id"]), {"total": "400.00"}, format="json").status_code
            == 409
        )

    def test_pending_invoice_has_no_payments_so_no_check(self, auth_client, upload):
        invoice_id = upload("pdf").json()["data"]["invoice_id"]
        response = auth_client.put(detail(invoice_id), {"total": "1.00"}, format="json")
        assert response.status_code == 200


class TestArchivedIsReadOnly:
    def test_put_on_archived_is_405_until_unarchived(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice()
        auth_client.post(f"{detail(invoice['id'])}archive/")

        response = auth_client.put(detail(invoice["id"]), {"description": "x"}, format="json")
        assert response.status_code == 405
        assert response.json()["error"] == {
            "message": "Unarchive the invoice before editing.",
            "code": "invoice_is_archived",
        }
        assert Invoice.objects.get(pk=invoice["id"]).description == ""

        assert auth_client.post(f"{detail(invoice['id'])}unarchive/").status_code == 200
        response = auth_client.put(detail(invoice["id"]), {"description": "x"}, format="json")
        assert response.status_code == 200
        assert response.json()["data"]["description"] == "x"

    def test_archive_unarchive_and_delete_still_work(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice()
        assert auth_client.post(f"{detail(invoice['id'])}archive/").status_code == 200
        assert auth_client.get(detail(invoice["id"])).status_code == 200
        assert auth_client.delete(detail(invoice["id"])).status_code == 200


class TestCrossWorkspaceIs403:
    def test_every_invoice_endpoint(
        self, auth_client, other_client, make_confirmed_invoice, upload
    ):
        confirmed = make_confirmed_invoice()["id"]
        pending = upload("pdf").json()["data"]["invoice_id"]
        calls = [
            ("get", confirmed, ""),
            ("put", confirmed, ""),
            ("delete", confirmed, ""),
            ("post", confirmed, "archive/"),
            ("get", confirmed, "extraction/"),
            ("post", pending, "confirm/"),
            ("post", pending, "extract/"),
            ("put", pending, ""),
            ("delete", pending, ""),
        ]
        for method, invoice_id, suffix in calls:
            response = getattr(other_client, method)(
                detail(invoice_id) + suffix, {"total": "1"}, format="json"
            )
            assert response.status_code == 403, (method, suffix, response.status_code)
            assert response.json()["error"]["code"] == "workspace_scope"

        auth_client.post(f"{detail(confirmed)}archive/")
        assert other_client.post(f"{detail(confirmed)}unarchive/").status_code == 403
        assert Invoice.objects.get(pk=confirmed).is_archived is True
        assert Invoice.objects.filter(pk=pending).exists()

    def test_unknown_or_malformed_id_is_still_404(self, auth_client):
        assert auth_client.get(detail(uuid.uuid4())).status_code == 404
        assert auth_client.get(detail("not-a-uuid")).status_code == 404
