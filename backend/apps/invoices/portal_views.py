"""Public invoice portal endpoints (no login; read-only; 410 when the link is invalid).

GET /api/invoice-portal/{token}/        invoice details (no internal ids)
GET /api/invoice-portal/{token}/logo/   the sender's logo
GET /api/invoice-portal/{token}/pdf/    the branded invoice PDF
POST /api/invoice-portal/{token}/razorpay-order/     Razorpay order for the balance
POST /api/invoice-portal/{token}/payment-callback/   checks Checkout's signature, confirms
                                                     the payment with Razorpay and records it
"""

from __future__ import annotations

import re

from django.http import Http404, HttpResponse
from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response

from apps.auth_ext.views import PublicAPIView
from apps.invoices import portal
from apps.invoices.pdf import render_invoice_pdf
from apps.payments import online
from apps.workspaces.logo import logo_response
from apps.workspaces.portal import link_error_response


def gone(exc=None) -> Response:
    return link_error_response(exc)


class InvoicePortalView(PublicAPIView):
    throttle_scope = "portal"

    def get(self, request: Request, token: str):
        try:
            invoice = portal.invoice_for_token(token)
        except portal.InvalidInvoiceToken as exc:
            return gone(exc)
        response = Response({"data": portal.payload(invoice)})
        response["Cache-Control"] = "private, no-store"
        return response


class InvoicePortalLogoView(PublicAPIView):
    throttle_scope = "portal"

    def get(self, request: Request, token: str):
        try:
            invoice = portal.invoice_for_token(token)
        except portal.InvalidInvoiceToken as exc:
            return gone(exc)
        response = logo_response(invoice.workspace)
        if response is None:
            raise Http404()
        return response


class InvoicePortalPdfView(PublicAPIView):
    throttle_scope = "portal_pdf"

    def get(self, request: Request, token: str):
        try:
            invoice = portal.invoice_for_token(token)
        except portal.InvalidInvoiceToken as exc:
            return gone(exc)
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", invoice.invoice_number or "invoice").strip("-")
        response = HttpResponse(render_invoice_pdf(invoice), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="invoice-{name}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response


class InvoicePortalRazorpayOrderView(PublicAPIView):
    """Create (or reuse) a Razorpay order so the client can pay from the portal."""

    throttle_scope = "portal_payment"

    def post(self, request: Request, token: str):
        try:
            invoice = portal.invoice_for_token(token)
        except portal.InvalidInvoiceToken as exc:
            return gone(exc)
        try:
            order = online.create_order_for(invoice)
        except online.OnlinePaymentError as exc:
            return Response(
                {"error": {"message": exc.message, "code": exc.code}}, status=exc.status
            )
        body = online.order_payload(order)
        body["prefill_email"] = (invoice.party.email if invoice.party else "") or None
        return Response({"data": body})


class InvoicePortalPaymentCallbackView(PublicAPIView):
    """Checkout's success handler posts here. The signature is checked, then the payment is
    confirmed with Razorpay's API and recorded (apps.payments.online); the webhook records it
    otherwise."""

    throttle_scope = "portal_payment"

    def post(self, request: Request, token: str):
        try:
            invoice = portal.invoice_for_token(token)
        except portal.InvalidInvoiceToken as exc:
            return gone(exc)
        return checkout_callback_response(invoice, request.data)


def checkout_callback_response(invoice, data) -> Response:
    """Shared by the portal and the in-app callback: 400 if the signature or order is wrong,
    else {"status": "verified", "recorded": bool}. recorded=False means Razorpay hasn't
    confirmed the capture yet; the webhook will record it."""
    data = data if isinstance(data, dict) else {}
    outcome = online.confirm_checkout_payment(
        invoice,
        str(data.get("razorpay_order_id") or ""),
        str(data.get("razorpay_payment_id") or ""),
        str(data.get("razorpay_signature") or ""),
    )
    if outcome == "invalid":
        return Response(
            {
                "error": {
                    "message": "The payment could not be verified.",
                    "code": "invalid_signature",
                }
            },
            status=status.HTTP_400_BAD_REQUEST,
        )
    recorded = outcome in ("recorded", "already_processed")
    return Response({"data": {"status": "verified", "recorded": recorded}})
