"""Invoice emails: "invoice sent", payment reminders and the mailto: draft.

Real emails carry the invoice PDF as an attachment. Portal links (and the remote logo,
which is served through the portal link) are included only when FRONTEND_URL is a public
address; on a local install they're left out, since a localhost link is useless to a
client. Nothing here puts internal ids, passwords or session tokens in an email.
"""

from __future__ import annotations

import re

from apps.invoices import portal
from apps.invoices.models import Invoice
from apps.invoices.pdf import render_invoice_pdf
from apps.invoices.services import status_for
from apps.workspaces import mailto
from apps.workspaces.email import get_portal_url, public_url, render_email, send_email
from apps.workspaces.models import Workspace
from utils.money import format_inr


def money(paise: int | None, currency: str) -> str:
    paise = paise or 0
    if currency == "INR":
        return format_inr(paise)
    whole, frac = divmod(abs(paise), 100)
    return f"{currency} {whole:,}.{frac:02d}"


def nice_date(value) -> str:
    return value.strftime("%d %b %Y") if value else "—"


def business_context(workspace: Workspace, logo_url: str | None) -> dict:
    return {
        "name": workspace.legal_name or workspace.name,
        "logo_url": logo_url,
        "email": workspace.email,
    }


def pdf_filename(number: str | None, fallback: str = "invoice") -> str:
    """ "INV-0001" -> "INV-0001.pdf"; characters a filename can't hold become "-"."""
    name = re.sub(r"[^A-Za-z0-9._-]+", "-", number or "").strip("-.")
    return f"{name or fallback}.pdf"


def invoice_attachment(invoice: Invoice) -> tuple[str, bytes, str]:
    return (pdf_filename(invoice.invoice_number), render_invoice_pdf(invoice), "application/pdf")


def _public_links(invoice: Invoice) -> tuple[str | None, str | None]:
    """(portal link, absolute logo URL) for an email, each None while not public."""
    if not invoice.share_token:
        return None, None
    link = get_portal_url(invoice.share_token)
    logo_path = portal.logo_url(invoice)
    logo = public_url(logo_path) if (link and logo_path) else None
    return link, logo


def _amounts(invoice: Invoice) -> tuple[int, int]:
    status = status_for(invoice, invoice.workspace)
    paid = status.amount_paid_paise if status else 0
    outstanding = status.outstanding_paise if status else (invoice.total_paise or 0)
    return paid, outstanding


def invoice_subject(invoice: Invoice) -> str:
    ws = invoice.workspace
    return f"Invoice {invoice.invoice_number or ''} from {ws.legal_name or ws.name}"


def send_invoice_email(invoice: Invoice, to: str) -> dict:
    """Email the invoice with its PDF attached (and its portal link when public).
    Returns send_email()'s result."""
    ws = invoice.workspace
    paid, outstanding = _amounts(invoice)
    details = [
        ("Invoice number", invoice.invoice_number or "—"),
        ("Invoice date", nice_date(invoice.invoice_date)),
        ("Due date", nice_date(invoice.due_date)),
        ("Invoice total", money(invoice.total_paise, invoice.currency)),
    ]
    if paid:
        details.append(("Paid so far", money(paid, invoice.currency)))
    details.append(("Amount due", money(outstanding, invoice.currency)))
    link, logo = _public_links(invoice)
    context = {
        "subject": invoice_subject(invoice),
        "business": business_context(ws, logo),
        "party_name": invoice.party.display_name if invoice.party else "",
        "invoice_number": invoice.invoice_number or "",
        "details": details,
        "notes": invoice.description,
        "portal_url": link,
        "attachment_name": pdf_filename(invoice.invoice_number),
    }
    html, text = render_email("invoice_sent", context)
    return send_email(
        to,
        context["subject"],
        html,
        text,
        attachments=[invoice_attachment(invoice)],
        reply_to=ws.email or None,
    )


def invoice_mailto(invoice: Invoice, to: str) -> str:
    """A pre-filled plain-text draft for the user's own mail app (they attach the PDF)."""
    ws = invoice.workspace
    _, outstanding = _amounts(invoice)
    party = invoice.party.display_name if invoice.party else ""
    body = mailto.compose_body(
        head=[
            f"Hello{' ' + party if party else ''},",
            "",
            f"Here is invoice {invoice.invoice_number or ''} from {ws.legal_name or ws.name}.",
        ],
        details=[
            ("Invoice number", invoice.invoice_number or "—"),
            ("Invoice date", nice_date(invoice.invoice_date)),
            ("Due date", nice_date(invoice.due_date)),
            ("Amount due", money(outstanding, invoice.currency)),
        ],
        notes=invoice.description,
        tail=["Please find the invoice PDF attached.", "", *mailto.sign_off(ws)],
    )
    return mailto.mailto_url(to, invoice_subject(invoice), body)


def _plural(days: int) -> str:
    return f"{days} day{'s' if days != 1 else ''}"


def reminder_subject(reminder_type: str, days: int) -> str:
    if reminder_type == "due_today":
        return "Payment due today"
    if reminder_type.startswith("overdue"):
        return f"Payment overdue by {_plural(days)}"
    return f"Payment due in {_plural(days)}"


def send_reminder_email(
    invoice: Invoice, to: str, reminder_type: str, days: int, unsubscribe_url: str | None
) -> dict:
    """`days` = days until due (due_soon) or days overdue (overdue_*); 0 for due_today."""
    ws = invoice.workspace
    _, outstanding = _amounts(invoice)
    if reminder_type == "due_today":
        timing = "is due today"
    elif reminder_type.startswith("overdue"):
        timing = f"was due on {nice_date(invoice.due_date)} and is now {_plural(days)} overdue"
    else:
        timing = f"is due in {_plural(days)}, on {nice_date(invoice.due_date)}"
    subject = (
        f"{reminder_subject(reminder_type, days)}: Invoice {invoice.invoice_number or ''} "
        f"from {ws.legal_name or ws.name}"
    )
    context = {
        "subject": subject,
        "business": business_context(ws, _public_links(invoice)[1]),
        "party_name": invoice.party.display_name if invoice.party else "",
        "invoice_number": invoice.invoice_number or "",
        "reminder_type": reminder_type,
        "overdue": reminder_type.startswith("overdue"),
        "timing_text": timing,
        "unsubscribe_url": unsubscribe_url,
        "details": [
            ("Invoice number", invoice.invoice_number or "—"),
            ("Due date", nice_date(invoice.due_date)),
            ("Amount due", money(outstanding, invoice.currency)),
        ],
        "portal_url": _public_links(invoice)[0],
        "attachment_name": pdf_filename(invoice.invoice_number),
    }
    html, text = render_email("payment_reminder", context)
    return send_email(
        to,
        subject,
        html,
        text,
        attachments=[invoice_attachment(invoice)],
        reply_to=ws.email or None,
        headers={"List-Unsubscribe": f"<{unsubscribe_url}>"} if unsubscribe_url else None,
    )
