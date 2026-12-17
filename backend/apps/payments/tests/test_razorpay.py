"""Phase 14: Razorpay online payments — order creation, portal, callback, webhook."""

import hashlib
import hmac
import json
from unittest import mock

import pytest

from apps.invoices import portal
from apps.invoices.models import Invoice
from apps.payments.models import Payment, RazorpayOrder
from apps.workspaces.models import AuditLog
from services import razorpay_service

pytestmark = pytest.mark.django_db

KEY_ID = "rzp_test_PublicKey1234"
KEY_SECRET = "test-key-secret-never-sent"
WEBHOOK_SECRET = "test-webhook-secret"


@pytest.fixture(autouse=True)
def _no_real_razorpay_calls():
    """Any attempt to reach Razorpay's API fails the test."""
    with mock.patch(
        "services.razorpay_service.get_client",
        side_effect=AssertionError("tests must not call Razorpay"),
    ):
        yield


@pytest.fixture
def enabled(settings):
    settings.RAZORPAY_ENABLED = True
    settings.RAZORPAY_KEY_ID = KEY_ID
    settings.RAZORPAY_KEY_SECRET = KEY_SECRET
    settings.RAZORPAY_WEBHOOK_SECRET = WEBHOOK_SECRET


@pytest.fixture
def gateway():
    """Mocked Razorpay order creation; returns sequential order ids."""
    counter = iter(range(1, 1000))
    with mock.patch(
        "services.razorpay_service.create_order",
        side_effect=lambda amount, receipt: {"id": f"order_TEST{next(counter)}", "amount": amount},
    ) as create:
        yield create


@pytest.fixture
def receivable(make_confirmed_invoice):
    """A confirmed incoming INR invoice of ₹1,000.00."""
    return make_confirmed_invoice(direction="incoming", invoice_number="RZ-1")


def portal_token(invoice_id) -> str:
    invoice = Invoice.objects.get(pk=invoice_id)
    return portal.ensure_share_token(invoice)


def sign(body: bytes, secret: str = WEBHOOK_SECRET) -> str:
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def captured_event(order_id: str, payment_id: str = "pay_TEST1", amount: int = 100000) -> bytes:
    return json.dumps(
        {
            "event": "payment.captured",
            "payload": {
                "payment": {
                    "entity": {
                        "id": payment_id,
                        "order_id": order_id,
                        "amount": amount,
                        "currency": "INR",
                        "status": "captured",
                        "email": "client@example.com",
                        "contact": "+919800000000",
                    }
                }
            },
        }
    ).encode()


def post_webhook(client, body: bytes, signature: str | None = None):
    return client.post(
        "/api/webhooks/razorpay/",
        data=body,
        content_type="application/json",
        HTTP_X_RAZORPAY_SIGNATURE=sign(body) if signature is None else signature,
    )


# --- signatures ------------------------------------------------------------------------


class TestSignatures:
    def test_verify_signature(self, enabled):
        good = hmac.new(KEY_SECRET.encode(), b"order_1|pay_1", hashlib.sha256).hexdigest()
        assert razorpay_service.verify_signature("order_1", "pay_1", good) is True
        assert razorpay_service.verify_signature("order_1", "pay_2", good) is False
        assert razorpay_service.verify_signature("order_1", "pay_1", "0" * 64) is False
        assert razorpay_service.verify_signature("order_1", "pay_1", "") is False

    def test_verify_webhook_signature(self, enabled):
        body = b'{"event":"payment.captured"}'
        assert razorpay_service.verify_webhook_signature(body, sign(body)) is True
        assert razorpay_service.verify_webhook_signature(body + b" ", sign(body)) is False
        assert razorpay_service.verify_webhook_signature(body, sign(body, "wrong")) is False

    def test_no_secret_never_verifies(self, settings):
        settings.RAZORPAY_WEBHOOK_SECRET = ""
        body = b"{}"
        assert razorpay_service.verify_webhook_signature(body, sign(body, "")) is False

    def test_mask_key_id(self):
        assert razorpay_service.mask_key_id("rzp_test_AbCdEf1234") == "rzp_test_••••1234"
        assert razorpay_service.mask_key_id("") == ""


# --- POST /api/invoices/{id}/razorpay-order/ -----------------------------------------------


class TestCreateOrder:
    def test_503_when_disabled(self, auth_client, receivable, gateway):
        response = auth_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/")
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "online_payments_disabled"
        gateway.assert_not_called()

    def test_503_when_enabled_without_keys(self, auth_client, receivable, settings, gateway):
        settings.RAZORPAY_ENABLED = True
        settings.RAZORPAY_KEY_ID = ""
        response = auth_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/")
        assert response.status_code == 503

    def test_success_returns_public_key_only(self, auth_client, receivable, enabled, gateway):
        response = auth_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/")
        assert response.status_code == 200, response.json()
        data = response.json()["data"]
        assert data == {
            "razorpay_order_id": "order_TEST1",
            "amount_paise": 100000,
            "amount": "1000.00",
            "currency": "INR",
            "key_id": KEY_ID,
        }
        assert KEY_SECRET not in response.content.decode()
        assert WEBHOOK_SECRET not in response.content.decode()
        gateway.assert_called_once_with(100000, receipt=receivable["id"][:40])
        order = RazorpayOrder.objects.get()
        assert (order.amount_paise, order.status) == (100000, "created")
        assert str(order.invoice_id) == receivable["id"]

    def test_amount_is_the_balance_due(self, auth_client, receivable, enabled, gateway):
        auth_client.post(
            f"/api/invoices/{receivable['id']}/payments/",
            {"amount": "400.00", "payment_date": "2026-12-01", "method": "cash"},
            format="json",
        )
        data = auth_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/").json()["data"]
        assert data["amount_paise"] == 60000

    def test_400_when_already_paid(self, auth_client, receivable, enabled, gateway):
        auth_client.post(
            f"/api/invoices/{receivable['id']}/payments/",
            {"amount": "1000.00", "payment_date": "2026-12-01", "method": "upi"},
            format="json",
        )
        response = auth_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/")
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invoice_already_paid"
        gateway.assert_not_called()

    def test_reuses_unpaid_order_for_same_amount(self, auth_client, receivable, enabled, gateway):
        first = auth_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/").json()
        second = auth_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/").json()
        assert first["data"]["razorpay_order_id"] == second["data"]["razorpay_order_id"]
        assert gateway.call_count == 1

    def test_pending_review_invoice_is_rejected(self, auth_client, upload, enabled, gateway):
        invoice_id = upload().json()["data"]["invoice_id"]
        response = auth_client.post(f"/api/invoices/{invoice_id}/razorpay-order/")
        assert response.status_code in (404, 409)
        gateway.assert_not_called()

    def test_payable_invoice_is_rejected(
        self, auth_client, make_confirmed_invoice, enabled, gateway
    ):
        bill = make_confirmed_invoice(direction="outgoing")
        response = auth_client.post(f"/api/invoices/{bill['id']}/razorpay-order/")
        assert response.status_code == 409
        gateway.assert_not_called()

    def test_other_workspace_is_403(self, other_client, receivable, enabled, gateway):
        response = other_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/")
        assert response.status_code == 403
        gateway.assert_not_called()

    def test_requires_login(self, api_client, receivable, enabled):
        response = api_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/")
        assert response.status_code in (401, 403)

    def test_gateway_error_is_502(self, auth_client, receivable, enabled):
        with mock.patch("services.razorpay_service.create_order", side_effect=OSError("boom")):
            response = auth_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/")
        assert response.status_code == 502
        assert response.json()["error"]["code"] == "payment_gateway_error"
        assert not RazorpayOrder.objects.exists()


# --- portal: flag, order, callback ---------------------------------------------------------


class TestPortal:
    def test_portal_flag(self, api_client, receivable, settings):
        token = portal_token(receivable["id"])
        assert (
            api_client.get(f"/api/invoice-portal/{token}/").json()["data"]["razorpay_enabled"]
            is False
        )
        settings.RAZORPAY_ENABLED = True
        settings.RAZORPAY_KEY_ID = KEY_ID
        settings.RAZORPAY_KEY_SECRET = KEY_SECRET
        assert (
            api_client.get(f"/api/invoice-portal/{token}/").json()["data"]["razorpay_enabled"]
            is True
        )

    def test_portal_order_with_token(self, api_client, receivable, enabled, gateway):
        token = portal_token(receivable["id"])
        response = api_client.post(f"/api/invoice-portal/{token}/razorpay-order/")
        assert response.status_code == 200, response.json()
        data = response.json()["data"]
        assert data["razorpay_order_id"] == "order_TEST1"
        assert data["key_id"] == KEY_ID and data["amount_paise"] == 100000
        assert KEY_SECRET not in response.content.decode()

    def test_portal_order_bad_token_is_410(self, api_client, receivable, enabled, gateway):
        response = api_client.post("/api/invoice-portal/not-a-token/razorpay-order/")
        assert response.status_code == 410
        gateway.assert_not_called()

    def test_portal_order_disabled_is_503(self, api_client, receivable, gateway):
        token = portal_token(receivable["id"])
        assert api_client.post(f"/api/invoice-portal/{token}/razorpay-order/").status_code == 503

    def test_callback_records_nothing_when_razorpay_unreachable(
        self, api_client, receivable, enabled, gateway
    ):
        token = portal_token(receivable["id"])
        api_client.post(f"/api/invoice-portal/{token}/razorpay-order/")
        good = hmac.new(KEY_SECRET.encode(), b"order_TEST1|pay_9", hashlib.sha256).hexdigest()
        url = f"/api/invoice-portal/{token}/payment-callback/"
        body = {"razorpay_order_id": "order_TEST1", "razorpay_payment_id": "pay_9"}
        ok = api_client.post(url, {**body, "razorpay_signature": good}, format="json")
        # Razorpay can't be asked (the autouse fixture blocks the API): left to the webhook.
        assert ok.status_code == 200
        assert ok.json()["data"] == {"status": "verified", "recorded": False}
        bad = api_client.post(url, {**body, "razorpay_signature": "0" * 64}, format="json")
        assert bad.status_code == 400
        assert not Payment.objects.exists()

    def test_callback_rejects_another_invoices_order(
        self, api_client, receivable, make_confirmed_invoice, enabled, gateway
    ):
        other = make_confirmed_invoice(direction="incoming", invoice_number="RZ-2")
        api_client.post(f"/api/invoice-portal/{portal_token(other['id'])}/razorpay-order/")
        good = hmac.new(KEY_SECRET.encode(), b"order_TEST1|pay_9", hashlib.sha256).hexdigest()
        response = api_client.post(
            f"/api/invoice-portal/{portal_token(receivable['id'])}/payment-callback/",
            {
                "razorpay_order_id": "order_TEST1",
                "razorpay_payment_id": "pay_9",
                "razorpay_signature": good,
            },
            format="json",
        )
        assert response.status_code == 400


# --- POST /api/webhooks/razorpay/ ----------------------------------------------------------


@pytest.fixture
def order(auth_client, receivable, enabled, gateway):
    auth_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/")
    return RazorpayOrder.objects.get()


class TestWebhook:
    def test_invalid_signature_is_400(self, api_client, order):
        response = post_webhook(
            api_client, captured_event(order.razorpay_order_id), signature="bad"
        )
        assert response.status_code == 400
        assert not Payment.objects.exists()

    def test_missing_signature_is_400(self, api_client, order):
        body = captured_event(order.razorpay_order_id)
        response = api_client.post(
            "/api/webhooks/razorpay/", data=body, content_type="application/json"
        )
        assert response.status_code == 400

    def test_payment_captured_records_payment(self, api_client, auth_client, order, receivable):
        response = post_webhook(api_client, captured_event(order.razorpay_order_id, "pay_ABC"))
        assert response.status_code == 200
        payment = Payment.objects.get()
        assert payment.amount_paise == 100000
        assert payment.method == "online" and payment.reference == "pay_ABC"
        assert payment.notes == "Razorpay payment pay_ABC"
        assert payment.created_by is None and payment.workspace_id == order.workspace_id
        order.refresh_from_db()
        assert order.status == "paid" and order.payment_id == payment.id
        detail = auth_client.get(f"/api/invoices/{receivable['id']}/").json()["data"]
        assert detail["payment_status"] == "paid"
        entry = AuditLog.objects.get(action="payment_added")
        assert entry.changes["razorpay_payment_id"] == "pay_ABC"
        assert "client@example.com" not in json.dumps(entry.changes)  # no raw payload

    def test_duplicate_event_is_idempotent(self, api_client, order):
        body = captured_event(order.razorpay_order_id, "pay_DUP")
        assert post_webhook(api_client, body).status_code == 200
        assert post_webhook(api_client, body).status_code == 200
        assert Payment.objects.count() == 1
        assert AuditLog.objects.filter(action="payment_added").count() == 1

    def test_unknown_order_is_ignored(self, api_client, order):
        assert post_webhook(api_client, captured_event("order_UNKNOWN")).status_code == 200
        assert not Payment.objects.exists()

    def test_amount_mismatch_is_not_recorded(self, api_client, order):
        body = captured_event(order.razorpay_order_id, amount=100)
        assert post_webhook(api_client, body).status_code == 200
        assert not Payment.objects.exists()
        order.refresh_from_db()
        assert order.status == "created"

    def test_other_events_are_ignored(self, api_client, order):
        body = json.dumps({"event": "payment.failed", "payload": {}}).encode()
        assert post_webhook(api_client, body).status_code == 200
        assert not Payment.objects.exists()

    def test_paid_meanwhile_records_confirmed_overpayment(
        self, api_client, auth_client, order, receivable
    ):
        auth_client.post(
            f"/api/invoices/{receivable['id']}/payments/",
            {"amount": "1000.00", "payment_date": "2026-12-01", "method": "cash"},
            format="json",
        )
        post_webhook(api_client, captured_event(order.razorpay_order_id, "pay_LATE"))
        online_payment = Payment.objects.get(method="online")
        assert online_payment.is_overpayment_confirmed is True

    def test_get_is_not_allowed(self, api_client):
        assert api_client.get("/api/webhooks/razorpay/").status_code == 405


class TestSettings:
    def test_disabled(self, auth_client):
        data = auth_client.get("/api/workspace/settings/").json()["data"]
        assert data["razorpay_enabled"] is False and data["razorpay_key_id_masked"] is None

    def test_enabled_shows_masked_key_never_secret(self, auth_client, enabled):
        response = auth_client.get("/api/workspace/settings/")
        data = response.json()["data"]
        assert data["razorpay_enabled"] is True
        assert data["razorpay_key_id_masked"] == "rzp_test_••••1234"
        body = response.content.decode()
        assert KEY_SECRET not in body and WEBHOOK_SECRET not in body and KEY_ID not in body


# --- Checkout callback records the payment once Razorpay confirms it ----------------------


def checkout_body(order_id="order_TEST1", payment_id="pay_CB1") -> dict:
    signature = hmac.new(
        KEY_SECRET.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256
    ).hexdigest()
    return {
        "razorpay_order_id": order_id,
        "razorpay_payment_id": payment_id,
        "razorpay_signature": signature,
    }


def razorpay_payment(order_id="order_TEST1", payment_id="pay_CB1", **overrides) -> dict:
    return {
        "id": payment_id,
        "order_id": order_id,
        "status": "captured",
        "amount": 100000,
        "currency": "INR",
        **overrides,
    }


class TestCheckoutCallbackRecords:
    def _portal_order(self, api_client, receivable):
        token = portal_token(receivable["id"])
        api_client.post(f"/api/invoice-portal/{token}/razorpay-order/")
        return f"/api/invoice-portal/{token}/payment-callback/"

    def test_portal_callback_records_and_marks_paid(
        self, api_client, auth_client, receivable, enabled, gateway
    ):
        url = self._portal_order(api_client, receivable)
        with mock.patch(
            "services.razorpay_service.fetch_payment", return_value=razorpay_payment()
        ) as fetch:
            response = api_client.post(url, checkout_body(), format="json")
        fetch.assert_called_once_with("pay_CB1")
        assert response.json()["data"] == {"status": "verified", "recorded": True}
        payment = Payment.objects.get()
        assert payment.amount_paise == 100000  # integer paise, the order's amount
        assert payment.method == Payment.Method.ONLINE and payment.reference == "pay_CB1"
        invoice = auth_client.get(f"/api/invoices/{receivable['id']}/").json()["data"]
        assert invoice["payment_status"] == "paid"
        assert RazorpayOrder.objects.get().status == RazorpayOrder.Status.PAID

        # The webhook arriving afterwards doesn't record it twice.
        response = post_webhook(api_client, captured_event("order_TEST1", "pay_CB1"))
        assert response.status_code == 200
        assert Payment.objects.count() == 1

    def test_not_captured_yet_is_left_to_the_webhook(
        self, api_client, receivable, enabled, gateway
    ):
        url = self._portal_order(api_client, receivable)
        with mock.patch(
            "services.razorpay_service.fetch_payment",
            return_value=razorpay_payment(status="authorized"),
        ):
            response = api_client.post(url, checkout_body(), format="json")
        assert response.json()["data"] == {"status": "verified", "recorded": False}
        assert not Payment.objects.exists()

    def test_payment_of_another_order_is_rejected(self, api_client, receivable, enabled, gateway):
        url = self._portal_order(api_client, receivable)
        with mock.patch(
            "services.razorpay_service.fetch_payment",
            return_value=razorpay_payment(order_id="order_OTHER"),
        ):
            response = api_client.post(url, checkout_body(), format="json")
        assert response.status_code == 400
        assert not Payment.objects.exists()

    def test_amount_mismatch_is_not_recorded(self, api_client, receivable, enabled, gateway):
        url = self._portal_order(api_client, receivable)
        with mock.patch(
            "services.razorpay_service.fetch_payment",
            return_value=razorpay_payment(amount=100),
        ):
            response = api_client.post(url, checkout_body(), format="json")
        assert response.json()["data"]["recorded"] is False
        assert not Payment.objects.exists()

    def test_in_app_collect_payment(self, auth_client, receivable, enabled, gateway):
        order = auth_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/").json()
        assert order["data"]["amount_paise"] == 100000
        with mock.patch("services.razorpay_service.fetch_payment", return_value=razorpay_payment()):
            response = auth_client.post(
                f"/api/invoices/{receivable['id']}/razorpay-verify/",
                checkout_body(),
                format="json",
            )
        assert response.status_code == 200, response.json()
        assert response.json()["data"]["recorded"] is True
        detail = auth_client.get(f"/api/invoices/{receivable['id']}/").json()["data"]
        assert detail["payment_status"] == "paid"
        # The invoice's transaction history lists it.
        payments = auth_client.get(f"/api/invoices/{receivable['id']}/payments/")
        assert payments.status_code == 200
        assert "pay_CB1" in payments.content.decode()

    def test_in_app_verify_is_workspace_scoped(
        self, auth_client, other_client, receivable, enabled, gateway
    ):
        auth_client.post(f"/api/invoices/{receivable['id']}/razorpay-order/")
        response = other_client.post(
            f"/api/invoices/{receivable['id']}/razorpay-verify/", checkout_body(), format="json"
        )
        assert response.status_code == 403
        assert not Payment.objects.exists()
