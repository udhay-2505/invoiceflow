"""Invoice emails (Phase 12): "invoice sent" and payment reminders.

Context values are pre-formatted strings, so templates stay simple. Nothing here puts
internal ids, passwords or session tokens in an email; the only token is the signed
portal link.
"""

from __future__ import annotations

from apps.invoices import portal
from apps.invoices.models import Invoice
from apps.invoices.services import status_for
from apps.workspaces.email import render_email, send_email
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


def _amounts(invoice: Invoice) -> tuple[int, int]:
    status = status_for(invoice, invoice.workspace)
    paid = status.amount_paid_paise if status else 0
    outstanding = status.outstanding_paise if status else (invoice.total_paise or 0)
    return paid, outstanding


def send_invoice_email(invoice: Invoice, to: str) -> bool:
    """Email the invoice with its portal link. The caller has ensured the share token."""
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
    context = {
        "subject": f"Invoice {invoice.invoice_number or ''} from {ws.legal_name or ws.name}",
        "business": business_context(ws, portal.logo_url(invoice, absolute=True)),
        "party_name": invoice.party.display_name if invoice.party else "",
        "invoice_number": invoice.invoice_number or "",
        "details": details,
        "notes": invoice.description,
        "portal_url": portal.portal_url(invoice),
    }
    html, text = render_email("invoice_sent", context)
    return send_email(to, context["subject"], html, text, reply_to=ws.email or None)


def _plural(days: int) -> str:
    return f"{days} day{'s' if days != 1 else ''}"


def reminder_subject(reminder_type: str, days: int) -> str:
    if reminder_type == "due_today":
        return "Payment due today"
    if reminder_type.startswith("overdue"):
        return f"Payment overdue by {_plural(days)}"
    return f"Payment due in {_plural(days)}"


def send_reminder_email(
    invoice: Invoice, to: str, reminder_type: str, days: int, unsubscribe_url: str
) -> bool:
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
        "business": business_context(ws, portal.logo_url(invoice, absolute=True)),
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
        "portal_url": portal.portal_url(invoice),
    }
    html, text = render_email("payment_reminder", context)
    return send_email(
        to,
        subject,
        html,
        text,
        reply_to=ws.email or None,
        headers={"List-Unsubscribe": f"<{unsubscribe_url}>"},
    )
