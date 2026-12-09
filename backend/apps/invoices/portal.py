"""Public invoice portal (Phase 12): the page an emailed invoice links to.

Token-scoped and read-only. The payload never contains internal ids, the workspace id or
user data. Amounts come from the status engine (paid / outstanding are derived).
"""

from __future__ import annotations

from django.conf import settings

from apps.invoices.line_items import line_item_payload
from apps.invoices.models import Invoice
from apps.invoices.services import status_for
from apps.workspaces import portal
from invoiceflow.utils.fields import paise_to_str

SALT = "invoiceflow.invoice-portal"


class InvalidInvoiceToken(Exception):
    pass


def ensure_share_token(invoice: Invoice) -> str:
    """Reuse the invoice's link while it has ≥7 days left; otherwise issue (and store) a new
    one. Caller holds the invoice row lock."""
    token = portal.fresh_token(SALT, invoice.share_token, invoice.id)
    if token != invoice.share_token:
        invoice.share_token = token
        invoice.save(update_fields=["share_token", "updated_at"])
    return token


def portal_url(invoice: Invoice) -> str:
    return f"{settings.FRONTEND_URL}/invoice-portal/{invoice.share_token}"


def logo_url(invoice: Invoice, *, absolute: bool = False) -> str | None:
    ws = invoice.workspace
    if not ws.logo or not invoice.share_token:
        return None
    path = f"/api/invoice-portal/{invoice.share_token}/logo/?v={int(ws.updated_at.timestamp())}"
    return f"{settings.FRONTEND_URL}{path}" if absolute else path


def invoice_for_token(token: str) -> Invoice:
    """The confirmed invoice behind a valid, current token; InvalidInvoiceToken otherwise."""
    try:
        invoice_id = portal.object_id_for(SALT, token)
    except portal.InvalidToken as exc:
        raise InvalidInvoiceToken() from exc
    invoice = (
        Invoice.objects.select_related("workspace", "party")
        .prefetch_related("line_items")
        .filter(pk=invoice_id, review_status=Invoice.ReviewStatus.CONFIRMED)
        .first()
    )
    if invoice is None or not invoice.share_token or invoice.share_token != token:
        raise InvalidInvoiceToken()
    return invoice


def payload(invoice: Invoice) -> dict:
    ws = invoice.workspace
    status = status_for(invoice, ws)
    lines = []
    for line in invoice.line_items.all():
        data = line_item_payload(line)
        data.pop("id")
        data.pop("item_id")
        lines.append(data)
    return {
        "invoice_number": invoice.invoice_number,
        "invoice_date": invoice.invoice_date.isoformat() if invoice.invoice_date else None,
        "due_date": invoice.due_date.isoformat() if invoice.due_date else None,
        "currency": invoice.currency,
        "party_name": invoice.party.display_name if invoice.party else None,
        "subtotal": paise_to_str(invoice.subtotal_paise),
        "discount": paise_to_str(invoice.discount_paise),
        "tax_amount": paise_to_str(invoice.tax_amount_paise),
        "total": paise_to_str(invoice.total_paise),
        "amount_paid": paise_to_str(status.amount_paid_paise) if status else "0.00",
        "outstanding": paise_to_str(status.outstanding_paise) if status else None,
        "payment_status": status.payment_status if status else None,
        "timing_status": status.timing_status if status else None,
        "days_until_due": status.days_until_due if status else None,
        "days_overdue": status.days_overdue if status else None,
        "line_items": lines,
        "notes": invoice.description,
        "business": {
            "name": ws.name,
            "legal_name": ws.legal_name,
            "address": ws.full_address,
            "gstin": ws.gstin,
            "pan": ws.pan,
            "phone": ws.phone,
            "email": ws.email,
            "website": ws.website,
            "logo_url": logo_url(invoice),
        },
        "pdf_url": f"/api/invoice-portal/{invoice.share_token}/pdf/",
    }
