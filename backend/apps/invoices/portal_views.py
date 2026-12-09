"""Public invoice portal endpoints (no login; read-only; 410 when the link is invalid).

GET /api/invoice-portal/{token}/        invoice details (no internal ids)
GET /api/invoice-portal/{token}/logo/   the sender's logo
GET /api/invoice-portal/{token}/pdf/    the branded invoice PDF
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
from apps.workspaces.logo import logo_response


def gone() -> Response:
    return Response(
        {"error": {"message": "This link has expired.", "code": "link_expired"}},
        status=status.HTTP_410_GONE,
    )


class InvoicePortalView(PublicAPIView):
    def get(self, request: Request, token: str):
        try:
            invoice = portal.invoice_for_token(token)
        except portal.InvalidInvoiceToken:
            return gone()
        response = Response({"data": portal.payload(invoice)})
        response["Cache-Control"] = "private, no-store"
        return response


class InvoicePortalLogoView(PublicAPIView):
    def get(self, request: Request, token: str):
        try:
            invoice = portal.invoice_for_token(token)
        except portal.InvalidInvoiceToken:
            return gone()
        response = logo_response(invoice.workspace)
        if response is None:
            raise Http404()
        return response


class InvoicePortalPdfView(PublicAPIView):
    def get(self, request: Request, token: str):
        try:
            invoice = portal.invoice_for_token(token)
        except portal.InvalidInvoiceToken:
            return gone()
        name = re.sub(r"[^A-Za-z0-9._-]+", "-", invoice.invoice_number or "invoice").strip("-")
        response = HttpResponse(render_invoice_pdf(invoice), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="invoice-{name}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response
