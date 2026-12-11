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


class InvalidInvoiceToken(portal.InvalidToken):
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
        raise InvalidInvoiceToken(expired=exc.expired) from exc
    invoice = (
        Invoice.objects.select_related("workspace", "party")
        .prefetch_related("line_items", "payments")
        .filter(pk=invoice_id, review_status=Invoice.ReviewStatus.CONFIRMED)
        .first()
    )
    if invoice is None or not invoice.share_token or invoice.share_token != token:
        raise InvalidInvoiceToken()
    return invoice


def workspace_public(ws, logo: str | None) -> dict:
    """The sender as a client may see it (no ids). Empty values are null."""
    return {
        "name": ws.name,
        "legal_name": ws.legal_name or None,
        "logo_url": logo,
        "email": ws.email or None,
        "phone": ws.phone or None,
        "website": ws.website or None,
        "address": ", ".join(ws.address_lines) or None,
        "gstin": ws.gstin or None,
    }


def invoice_public(invoice: Invoice) -> dict:
    """One invoice for the portal: amounts as decimal strings, status from the engine,
    payment history (date, amount, method). Never ids, references or notes on payments."""
    status = status_for(invoice, invoice.workspace)
    lines = []
    for line in invoice.line_items.all():
        data = line_item_payload(line)
        data.pop("id")
        data.pop("item_id")
        lines.append(data)
    payments = [
        {
            "payment_date": payment.payment_date.isoformat(),
            "amount": paise_to_str(payment.amount_paise),
            "method": payment.method,
        }
        for payment in invoice.payments.order_by("payment_date", "created_at")
    ]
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
        "notes": invoice.description,
        "line_items": lines,
        "payments": payments,
        "pdf_url": f"/api/invoice-portal/{invoice.share_token}/pdf/",
    }


def payload(invoice: Invoice) -> dict:
    """GET /api/invoice-portal/{token}/ (Phase 13 shape): {"invoice": …, "workspace": …}."""
    from apps.payments.online import payable_online

    return {
        "invoice": invoice_public(invoice),
        "workspace": workspace_public(invoice.workspace, logo_url(invoice)),
        # Phase 14: whether this invoice can be paid online (feature on, receivable, INR).
        "razorpay_enabled": payable_online(invoice),
    }
