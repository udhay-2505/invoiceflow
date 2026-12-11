"""Public invoice portal endpoints (no login; read-only; 410 when the link is invalid).

GET /api/invoice-portal/{token}/        invoice details (no internal ids)
GET /api/invoice-portal/{token}/logo/   the sender's logo
GET /api/invoice-portal/{token}/pdf/    the branded invoice PDF
POST /api/invoice-portal/{token}/razorpay-order/     Razorpay order for the balance
POST /api/invoice-portal/{token}/payment-callback/   checks Checkout's signature only (the
                                                     webhook records the payment)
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
from apps.payments.models import RazorpayOrder
from apps.workspaces.logo import logo_response
from apps.workspaces.portal import link_error_response
from services import razorpay_service


def gone(exc=None) -> Response:
    return link_error_response(exc)


class InvoicePortalView(PublicAPIView):
    def get(self, request: Request, token: str):
        try:
            invoice = portal.invoice_for_token(token)
        except portal.InvalidInvoiceToken as exc:
            return gone(exc)
        response = Response({"data": portal.payload(invoice)})
        response["Cache-Control"] = "private, no-store"
        return response


class InvoicePortalLogoView(PublicAPIView):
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
    """Checkout's success handler posts here. Only the signature is checked, so the page can
    say "payment successful"; the Payment itself is recorded by the verified webhook."""

    def post(self, request: Request, token: str):
        try:
            invoice = portal.invoice_for_token(token)
        except portal.InvalidInvoiceToken as exc:
            return gone(exc)
        data = request.data if isinstance(request.data, dict) else {}
        order_id = str(data.get("razorpay_order_id") or "")
        payment_id = str(data.get("razorpay_payment_id") or "")
        signature = str(data.get("razorpay_signature") or "")
        belongs = RazorpayOrder.objects.filter(
            workspace_id=invoice.workspace_id, invoice=invoice, razorpay_order_id=order_id
        ).exists()
        if not belongs or not razorpay_service.verify_signature(order_id, payment_id, signature):
            return Response(
                {
                    "error": {
                        "message": "The payment could not be verified.",
                        "code": "invalid_signature",
                    }
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({"data": {"status": "verified"}})
