"""Payments: balance, idempotency, overpayment, duplicates, status, security, edit/delete."""

import uuid
from datetime import date, timedelta
from unittest import mock

import pytest
from django.db import IntegrityError

from apps.documents.models import Document
from apps.invoices.models import Invoice
from apps.payments.models import Payment
from apps.payments.services import get_invoice_balance

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 7)


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY):
        yield TODAY


@pytest.fixture
def invoice(make_confirmed_invoice):
    """A confirmed ₹1,000.00 invoice due in 30 days."""
    return make_confirmed_invoice(total="1000.00", due_date=str(TODAY + timedelta(days=30)))


def payments_url(invoice_id) -> str:
    return f"/api/invoices/{invoice_id}/payments/"


def pay(client, invoice_id, amount="100.00", **extra):
    payload = {"amount": amount, "payment_date": str(TODAY), "method": "upi", **extra}
    return client.post(payments_url(invoice_id), payload, format="json")


def invoice_detail(client, invoice_id) -> dict:
    return client.get(f"/api/invoices/{invoice_id}/").json()["data"]


def listed(client, invoice_id) -> dict:
    rows = client.get("/api/invoices/").json()["data"]
    return next(r for r in rows if r["id"] == invoice_id)


class TestBalance:
    def test_no_payments(self, auth_client, invoice):
        body = auth_client.get(payments_url(invoice["id"])).json()["data"]
        assert body["payments"] == []
        assert body["balance"] == {
            "amount_paid": "0.00",
            "outstanding": "1000.00",
            "overpaid": "0.00",
        }
        assert get_invoice_balance(invoice["id"]) == {
            "amount_paid_paise": 0,
            "outstanding_paise": 100000,
            "overpaid_paise": 0,
        }

    def test_partial_payment(self, auth_client, invoice):
        response = pay(auth_client, invoice["id"], "400.50")
        assert response.status_code == 201, response.json()
        assert response.json()["data"]["balance"] == {
            "amount_paid": "400.50",
            "outstanding": "599.50",
            "overpaid": "0.00",
        }
        detail = invoice_detail(auth_client, invoice["id"])
        assert detail["payment_status"] == "partially_paid"
        assert (detail["amount_paid"], detail["outstanding"]) == ("400.50", "599.50")

    def test_exact_full_payment(self, auth_client, invoice):
        pay(auth_client, invoice["id"], "1000.00")
        detail = invoice_detail(auth_client, invoice["id"])
        assert detail["payment_status"] == "paid"
        assert (detail["outstanding"], detail["overpaid"]) == ("0.00", "0.00")

    def test_overpayment(self, auth_client, invoice):
        pay(auth_client, invoice["id"], "1250.00", is_overpayment_confirmed=True)
        detail = invoice_detail(auth_client, invoice["id"])
        assert detail["payment_status"] == "paid"
        assert (detail["amount_paid"], detail["outstanding"], detail["overpaid"]) == (
            "1250.00",
            "0.00",
            "250.00",
        )

    def test_multiple_partials_summing_to_full(self, auth_client, invoice):
        for amount in ("300.00", "300.00", "400.00"):
            assert pay(
                auth_client, invoice["id"], amount, payment_date="2026-12-01"
            ).status_code in (
                200,
                201,
            )
        assert invoice_detail(auth_client, invoice["id"])["payment_status"] == "paid"
        assert listed(auth_client, invoice["id"])["payment_status"] == "paid"

    def test_list_and_detail_agree(self, auth_client, invoice, make_confirmed_invoice):
        """SQL annotations (list) and the pure function (detail) must match."""
        other = make_confirmed_invoice(total="500.00")
        pay(auth_client, invoice["id"], "250.00")
        pay(auth_client, other["id"], "500.00")
        for inv in (invoice, other):
            row, single = listed(auth_client, inv["id"]), invoice_detail(auth_client, inv["id"])
            for key in (
                "payment_status",
                "timing_status",
                "amount_paid",
                "outstanding",
                "overpaid",
            ):
                assert row[key] == single[key], key

    def test_list_rows_not_multiplied_by_payments(self, auth_client, invoice):
        for n in range(3):
            pay(auth_client, invoice["id"], "10.00", reference=f"r{n}")
        body = auth_client.get("/api/invoices/").json()
        assert body["meta"]["total"] == 1
        assert body["data"][0]["amount_paid"] == "30.00"


class TestIdempotency:
    def test_same_key_returns_existing(self, auth_client, invoice):
        key = str(uuid.uuid4())
        first = pay(auth_client, invoice["id"], "100.00", idempotency_key=key)
        second = pay(auth_client, invoice["id"], "100.00", idempotency_key=key)
        assert first.status_code == 201
        assert second.status_code == 200
        assert second.json()["data"]["payment"]["id"] == first.json()["data"]["payment"]["id"]
        assert Payment.objects.count() == 1
        assert second.json()["data"]["balance"]["amount_paid"] == "100.00"

    def test_same_key_different_body_returns_existing(self, auth_client, invoice):
        key = str(uuid.uuid4())
        pay(auth_client, invoice["id"], "100.00", idempotency_key=key)
        replay = pay(auth_client, invoice["id"], "999.00", idempotency_key=key)
        assert replay.status_code == 200
        assert replay.json()["data"]["payment"]["amount"] == "100.00"
        assert Payment.objects.count() == 1

    def test_new_key_same_amount_and_date_creates_second(self, auth_client, invoice):
        pay(auth_client, invoice["id"], "100.00", idempotency_key=str(uuid.uuid4()))
        response = pay(auth_client, invoice["id"], "100.00", idempotency_key=str(uuid.uuid4()))
        assert response.status_code == 201
        assert Payment.objects.count() == 2

    def test_key_from_another_invoice_is_409(self, auth_client, invoice, make_confirmed_invoice):
        other = make_confirmed_invoice(total="500.00")
        key = str(uuid.uuid4())
        pay(auth_client, invoice["id"], "100.00", idempotency_key=key)
        response = pay(auth_client, other["id"], "100.00", idempotency_key=key)
        assert response.status_code == 409
        assert Payment.objects.count() == 1

    def test_key_from_another_workspace_does_not_leak(
        self, auth_client, other_client, invoice, make_confirmed_invoice, other_user
    ):
        from apps.parties.models import Party

        theirs = make_confirmed_invoice(
            client=other_client,
            party_obj=Party.objects.create(
                workspace=other_user.profile.workspace, type="customer", display_name="B"
            ),
        )
        key = str(uuid.uuid4())
        pay(other_client, theirs["id"], "100.00", idempotency_key=key)
        response = pay(auth_client, invoice["id"], "100.00", idempotency_key=key)
        assert response.status_code == 409
        assert "payment" not in response.json().get("data", {})

    def test_key_generated_when_missing(self, auth_client, invoice):
        body = pay(auth_client, invoice["id"]).json()["data"]
        assert uuid.UUID(body["payment"]["idempotency_key"])

    def test_db_enforces_unique_key(self, user, invoice):
        key = uuid.uuid4()
        common = {
            "workspace": user.profile.workspace,
            "invoice_id": invoice["id"],
            "amount_paise": 100,
            "payment_date": TODAY,
            "method": "cash",
            "created_by": user,
        }
        Payment.objects.create(idempotency_key=key, **common)
        with pytest.raises(IntegrityError):
            Payment.objects.create(idempotency_key=key, **common)


class TestOverpayment:
    def test_requires_confirmation(self, auth_client, invoice):
        pay(auth_client, invoice["id"], "800.00")
        response = pay(auth_client, invoice["id"], "300.00")
        assert response.status_code == 409
        body = response.json()
        assert body["requires_overpayment_confirmation"] is True
        assert body["overpaid_by"] == "100.00"
        assert body["error"]["code"] == "overpayment_requires_confirmation"
        assert Payment.objects.count() == 1

    def test_confirmed_overpayment_is_created(self, auth_client, invoice):
        pay(auth_client, invoice["id"], "800.00")
        response = pay(auth_client, invoice["id"], "300.00", is_overpayment_confirmed=True)
        assert response.status_code == 201
        assert response.json()["data"]["payment"]["is_overpayment_confirmed"] is True
        assert response.json()["data"]["balance"]["overpaid"] == "100.00"

    def test_flag_not_set_when_not_actually_overpaying(self, auth_client, invoice):
        body = pay(auth_client, invoice["id"], "100.00", is_overpayment_confirmed=True).json()
        assert body["data"]["payment"]["is_overpayment_confirmed"] is False

    def test_paying_more_on_already_overpaid_needs_confirmation(self, auth_client, invoice):
        pay(auth_client, invoice["id"], "1100.00", is_overpayment_confirmed=True)
        response = pay(auth_client, invoice["id"], "1.00")
        assert response.status_code == 409
        assert response.json()["overpaid_by"] == "101.00"

    def test_paid_invoice_is_never_overdue(self, auth_client, make_confirmed_invoice):
        past_due = make_confirmed_invoice(total="1000.00", due_date=str(TODAY - timedelta(days=10)))
        pay(auth_client, past_due["id"], "1200.00", is_overpayment_confirmed=True)
        for body in (
            invoice_detail(auth_client, past_due["id"]),
            listed(auth_client, past_due["id"]),
        ):
            assert body["payment_status"] == "paid"
            assert body["timing_status"] is None
            assert body["display_badge"] == "paid"


class TestDuplicateWarning:
    def test_same_amount_and_date_warns_but_creates(self, auth_client, invoice):
        first = pay(auth_client, invoice["id"], "100.00")
        assert "warning" not in first.json()["data"]
        second = pay(auth_client, invoice["id"], "100.00")
        assert second.status_code == 201
        assert second.json()["data"]["warning"] == "duplicate_payment"
        assert Payment.objects.count() == 2

    def test_different_date_does_not_warn(self, auth_client, invoice):
        pay(auth_client, invoice["id"], "100.00")
        response = pay(auth_client, invoice["id"], "100.00", payment_date="2026-12-01")
        assert "warning" not in response.json()["data"]


class TestStatusWithPayments:
    def test_fully_paid_past_due(self, auth_client, make_confirmed_invoice):
        inv = make_confirmed_invoice(total="500.00", due_date=str(TODAY - timedelta(days=5)))
        pay(auth_client, inv["id"], "500.00")
        body = invoice_detail(auth_client, inv["id"])
        assert (body["payment_status"], body["timing_status"]) == ("paid", None)

    def test_partially_paid_past_due(self, auth_client, make_confirmed_invoice):
        inv = make_confirmed_invoice(total="500.00", due_date=str(TODAY - timedelta(days=5)))
        pay(auth_client, inv["id"], "100.00")
        for body in (invoice_detail(auth_client, inv["id"]), listed(auth_client, inv["id"])):
            assert (body["payment_status"], body["timing_status"]) == ("partially_paid", "overdue")
            assert body["display_badge"] == "overdue"


class TestValidation:
    @pytest.mark.parametrize(
        ("payload", "field"),
        [
            ({"amount": "0"}, "amount"),
            ({"amount": "-5"}, "amount"),
            ({"amount": "abc"}, "amount"),
            ({"amount": ""}, "amount"),
            ({"amount": 12.5}, "amount"),
            ({"payment_date": "2026-13-01"}, "payment_date"),
            ({"payment_date": None}, "payment_date"),
            ({"method": "bitcoin"}, "method"),
            ({"reference": "x" * 256}, "reference"),
            ({"idempotency_key": "not-a-uuid"}, "idempotency_key"),
        ],
    )
    def test_invalid_input_is_422(self, auth_client, invoice, payload, field):
        base = {"amount": "100.00", "payment_date": str(TODAY), "method": "upi"}
        response = auth_client.post(payments_url(invoice["id"]), {**base, **payload}, format="json")
        assert response.status_code == 422
        assert field in response.json()["error"]["fields"]
        assert Payment.objects.count() == 0

    def test_required_fields(self, auth_client, invoice):
        response = auth_client.post(payments_url(invoice["id"]), {}, format="json")
        assert {"amount", "payment_date", "method"} <= set(response.json()["error"]["fields"])

    @pytest.mark.parametrize("fields", [{"amount_paise": 0}, {"amount_paise": -1}, {"method": "x"}])
    def test_db_constraints(self, user, invoice, fields):
        data = {
            "workspace": user.profile.workspace,
            "invoice_id": invoice["id"],
            "amount_paise": 100,
            "payment_date": TODAY,
            "method": "cash",
            "created_by": user,
            **fields,
        }
        with pytest.raises(IntegrityError):
            Payment.objects.create(**data)


class TestSecurity:
    def test_unauthenticated(self, api_client, auth_client, invoice):
        payment_id = pay(auth_client, invoice["id"]).json()["data"]["payment"]["id"]
        assert api_client.get(payments_url(invoice["id"])).status_code == 401
        assert pay(api_client, invoice["id"]).status_code == 401
        assert api_client.put(f"/api/payments/{payment_id}/", {}, format="json").status_code == 401
        assert api_client.delete(f"/api/payments/{payment_id}/").status_code == 401

    def test_other_workspace_is_403(self, auth_client, other_client, invoice):
        payment_id = pay(auth_client, invoice["id"]).json()["data"]["payment"]["id"]
        assert other_client.get(payments_url(invoice["id"])).status_code == 403
        assert pay(other_client, invoice["id"]).status_code == 403
        response = other_client.put(
            f"/api/payments/{payment_id}/", {"amount": "1.00"}, format="json"
        )
        assert response.status_code == 403
        assert other_client.delete(f"/api/payments/{payment_id}/").status_code == 403
        assert other_client.get(f"/api/payments/{payment_id}/documents/").status_code == 403
        assert Payment.objects.get(pk=payment_id).amount_paise == 10000

    def test_unknown_ids_are_404(self, auth_client):
        missing = "00000000-0000-0000-0000-000000000000"
        assert auth_client.get(payments_url(missing)).status_code == 404
        assert auth_client.delete(f"/api/payments/{missing}/").status_code == 404

    def test_pending_review_invoice_is_409(self, auth_client, upload):
        pending = upload().json()["data"]["invoice_id"]
        auth_client.put(f"/api/invoices/{pending}/", {"total": "100"}, format="json")
        response = pay(auth_client, pending)
        assert response.status_code == 409
        assert not Payment.objects.exists()


class TestEditAndDelete:
    def test_put_updates_amount_and_balance(self, auth_client, invoice):
        payment_id = pay(auth_client, invoice["id"], "100.00").json()["data"]["payment"]["id"]
        response = auth_client.put(
            f"/api/payments/{payment_id}/",
            {"amount": "600.00", "method": "cash", "reference": "R-1", "notes": "Cash at office"},
            format="json",
        )
        assert response.status_code == 200, response.json()
        body = response.json()["data"]
        assert body["payment"]["amount"] == "600.00"
        assert (body["payment"]["method"], body["payment"]["reference"]) == ("cash", "R-1")
        assert body["balance"] == {
            "amount_paid": "600.00",
            "outstanding": "400.00",
            "overpaid": "0.00",
        }
        assert invoice_detail(auth_client, invoice["id"])["outstanding"] == "400.00"

    def test_put_cannot_change_idempotency_key(self, auth_client, invoice):
        created = pay(auth_client, invoice["id"]).json()["data"]["payment"]
        auth_client.put(
            f"/api/payments/{created['id']}/",
            {"idempotency_key": str(uuid.uuid4()), "notes": "x"},
            format="json",
        )
        assert (
            str(Payment.objects.get(pk=created["id"]).idempotency_key) == created["idempotency_key"]
        )

    def test_put_into_overpayment_needs_confirmation(self, auth_client, invoice):
        payment_id = pay(auth_client, invoice["id"], "900.00").json()["data"]["payment"]["id"]
        url = f"/api/payments/{payment_id}/"
        response = auth_client.put(url, {"amount": "1100.00"}, format="json")
        assert response.status_code == 409
        assert response.json()["overpaid_by"] == "100.00"
        assert Payment.objects.get(pk=payment_id).amount_paise == 90000
        ok = auth_client.put(
            url, {"amount": "1100.00", "is_overpayment_confirmed": True}, format="json"
        )
        assert ok.status_code == 200
        assert ok.json()["data"]["payment"]["is_overpayment_confirmed"] is True

    def test_editing_other_fields_of_overpaid_invoice_needs_no_reconfirm(
        self, auth_client, invoice
    ):
        payment_id = pay(
            auth_client, invoice["id"], "1100.00", is_overpayment_confirmed=True
        ).json()["data"]["payment"]["id"]
        response = auth_client.put(
            f"/api/payments/{payment_id}/", {"reference": "UTR-9"}, format="json"
        )
        assert response.status_code == 200
        reduce = auth_client.put(
            f"/api/payments/{payment_id}/", {"amount": "900.00"}, format="json"
        )
        assert reduce.status_code == 200
        assert reduce.json()["data"]["payment"]["is_overpayment_confirmed"] is False

    def test_put_validation(self, auth_client, invoice):
        payment_id = pay(auth_client, invoice["id"]).json()["data"]["payment"]["id"]
        response = auth_client.put(f"/api/payments/{payment_id}/", {"amount": "0"}, format="json")
        assert response.status_code == 422

    def test_delete_recalculates_balance_and_status(self, auth_client, invoice):
        payment_id = pay(auth_client, invoice["id"], "1000.00").json()["data"]["payment"]["id"]
        assert invoice_detail(auth_client, invoice["id"])["payment_status"] == "paid"
        response = auth_client.delete(f"/api/payments/{payment_id}/")
        assert response.status_code == 200
        assert response.json()["data"] == {
            "id": payment_id,
            "balance": {"amount_paid": "0.00", "outstanding": "1000.00", "overpaid": "0.00"},
        }
        assert not Payment.objects.exists()
        assert invoice_detail(auth_client, invoice["id"])["payment_status"] == "unpaid"


class TestReceipts:
    def test_upload_list_and_stream(self, auth_client, invoice):
        from conftest import sample_file

        payment_id = pay(auth_client, invoice["id"]).json()["data"]["payment"]["id"]
        url = f"/api/payments/{payment_id}/documents/"
        response = auth_client.post(url, {"file": sample_file("png")}, format="multipart")
        assert response.status_code == 201, response.json()
        document = Document.objects.get(pk=response.json()["data"]["id"])
        assert str(document.payment_id) == payment_id and document.invoice_id is None
        assert document.mime_type == "image/png"

        listed_docs = auth_client.get(url).json()["data"]
        assert [d["id"] for d in listed_docs] == [str(document.id)]
        payments = auth_client.get(payments_url(invoice["id"])).json()["data"]["payments"]
        assert payments[0]["documents"][0]["id"] == str(document.id)
        assert auth_client.get(listed_docs[0]["file_url"]).status_code == 200

    def test_receipt_validation(self, auth_client, invoice):
        from conftest import sample_file

        payment_id = pay(auth_client, invoice["id"]).json()["data"]["payment"]["id"]
        response = auth_client.post(
            f"/api/payments/{payment_id}/documents/",
            {"file": sample_file("docx")},
            format="multipart",
        )
        assert response.status_code == 422
        assert "file" in response.json()["error"]["fields"]

    def test_deleting_payment_removes_receipts_and_files(self, auth_client, invoice, upload_dir):
        from conftest import sample_file

        payment_id = pay(auth_client, invoice["id"]).json()["data"]["payment"]["id"]
        auth_client.post(
            f"/api/payments/{payment_id}/documents/",
            {"file": sample_file("pdf")},
            format="multipart",
        )
        files_before = [p for p in upload_dir.rglob("*") if p.is_file()]
        auth_client.delete(f"/api/payments/{payment_id}/")
        files_after = [p for p in upload_dir.rglob("*") if p.is_file()]
        assert len(files_before) - len(files_after) == 1
        assert not Document.objects.filter(payment_id=payment_id).exists()
        # The invoice's own document is untouched.
        assert Document.objects.filter(invoice_id=invoice["id"]).count() == 1


class TestCascades:
    def test_workspace_delete_cascades_payments(self, auth_client, invoice, user):
        pay(auth_client, invoice["id"])
        user.profile.workspace.delete()
        assert not Payment.objects.exists()
        assert not Invoice.objects.exists()
