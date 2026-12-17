"""Thin wrapper around the Razorpay API (Phase 14).

Only RAZORPAY_KEY_ID ever leaves the server. RAZORPAY_KEY_SECRET and
RAZORPAY_WEBHOOK_SECRET are used here, for API calls and HMAC checks, and nowhere else.
"""

from __future__ import annotations

import hashlib
import hmac

import razorpay
from django.conf import settings

REQUEST_TIMEOUT_SECONDS = 15


def is_enabled() -> bool:
    """Feature flag: RAZORPAY_ENABLED and both API keys present."""
    return bool(
        settings.RAZORPAY_ENABLED and settings.RAZORPAY_KEY_ID and settings.RAZORPAY_KEY_SECRET
    )


def get_client() -> razorpay.Client:
    client = razorpay.Client(auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET))
    client.set_app_details({"title": "InvoiceBook", "version": "1.0"})
    client.session.request = _with_timeout(client.session.request)
    return client


def _with_timeout(request):
    def wrapped(method, url, **kwargs):
        kwargs.setdefault("timeout", REQUEST_TIMEOUT_SECONDS)
        return request(method, url, **kwargs)

    return wrapped


def create_order(amount_paise: int, receipt: str) -> dict:
    """Create an order on Razorpay; returns its response dict (id, amount, currency, ...)."""
    client = get_client()
    return client.order.create(
        data={
            "amount": amount_paise,
            "currency": "INR",
            "receipt": receipt,
            "payment_capture": 1,
        }
    )


def fetch_payment(payment_id: str) -> dict:
    """The payment as Razorpay holds it (id, order_id, status, amount, currency, ...)."""
    return get_client().payment.fetch(payment_id)


def _hmac_matches(secret: str, message: bytes, signature: str) -> bool:
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def verify_signature(
    razorpay_order_id: str, razorpay_payment_id: str, razorpay_signature: str
) -> bool:
    """Checkout callback signature: HMAC-SHA256(order_id|payment_id, key secret)."""
    message = f"{razorpay_order_id}|{razorpay_payment_id}".encode()
    return _hmac_matches(settings.RAZORPAY_KEY_SECRET, message, razorpay_signature)


def verify_webhook_signature(payload_body: bytes, signature: str) -> bool:
    """Webhook signature: HMAC-SHA256(raw request body, webhook secret)."""
    return _hmac_matches(settings.RAZORPAY_WEBHOOK_SECRET, payload_body, signature)


def mask_key_id(key_id: str) -> str:
    """rzp_test_AbCdEf1234 -> rzp_test_••••1234 (the key id is public, but shown masked)."""
    if not key_id:
        return ""
    prefix = next((p for p in ("rzp_test_", "rzp_live_") if key_id.startswith(p)), "")
    return f"{prefix}••••{key_id[-4:]}"
