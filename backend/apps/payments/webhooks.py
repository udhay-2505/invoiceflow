"""POST /api/webhooks/razorpay/ — Razorpay calls this directly (no session, no CSRF).

The raw body is HMAC-checked against X-Razorpay-Signature with RAZORPAY_WEBHOOK_SECRET
BEFORE anything is parsed or recorded; an invalid signature is a 400. payment.captured
records the Payment (idempotently, see apps.payments.online); every other event is
acknowledged with 200 and ignored. Nothing from the payload is logged except ids.
"""

from __future__ import annotations

import json
import logging

from django.http import HttpRequest, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.payments import online
from services import razorpay_service

logger = logging.getLogger(__name__)


@csrf_exempt
@require_POST
def razorpay_webhook(request: HttpRequest) -> JsonResponse:
    body = request.body  # raw bytes, read before any parsing
    signature = request.headers.get("X-Razorpay-Signature", "")
    if not razorpay_service.verify_webhook_signature(body, signature):
        logger.warning("Razorpay webhook rejected: invalid or missing signature")
        return JsonResponse(
            {"error": {"message": "Invalid signature.", "code": "invalid_signature"}},
            status=400,
        )
    try:
        event = json.loads(body)
    except ValueError:
        return JsonResponse(
            {"error": {"message": "Invalid JSON.", "code": "invalid_payload"}}, status=400
        )

    if event.get("event") == "payment.captured":
        entity = (((event.get("payload") or {}).get("payment") or {}).get("entity")) or {}
        outcome = online.handle_payment_captured(entity)
        logger.info(
            "Razorpay payment.captured %s (order %s): %s",
            entity.get("id"),
            entity.get("order_id"),
            outcome,
        )
    return JsonResponse({"status": "ok"})
