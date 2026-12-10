"""Estimate business logic: lines, derived status, portal tokens, conversion to an invoice.

Status is derived (utils/status.py) from sent_at / accepted_at / rejected_at /
converted_invoice and valid_until; nothing here stores a status.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import QuerySet
from django.utils import timezone

from apps.estimates.models import Estimate, EstimateLineItem
from apps.invoices import line_items as line_math
from apps.invoices.models import Invoice
from apps.invoices.numbering import generate_invoice_number
from apps.invoices.services import refresh_duplicate_flag, workspace_today
from apps.workspaces import portal
from apps.workspaces.models import Workspace
from invoiceflow.utils.exceptions import Conflict
from invoiceflow.utils.fields import paise_to_str
from utils.status import derive_estimate_status, estimate_status_annotation

PORTAL_SALT = "invoiceflow.estimate-portal"
PORTAL_MAX_AGE = 30 * 24 * 60 * 60  # 30 days, in seconds


# --- status -----------------------------------------------------------------------


def status_of(estimate: Estimate, today=None) -> str:
    return derive_estimate_status(
        sent_at=estimate.sent_at,
        accepted_at=estimate.accepted_at,
        rejected_at=estimate.rejected_at,
        converted_invoice_id=estimate.converted_invoice_id,
        valid_until=estimate.valid_until,
        today=today or workspace_today(estimate.workspace),
    )


def annotate_status(qs: QuerySet, workspace: Workspace) -> QuerySet:
    return qs.annotate(status=estimate_status_annotation(workspace_today(workspace)))


# --- lines ------------------------------------------------------------------------


def computed_totals(lines: list[dict]) -> line_math.InvoiceAmounts:
    return line_math.sum_lines(
        [
            line_math.compute_line(
                line["unit_price_paise"],
                line["quantity"],
                line["tax_rate_bps"],
                line["discount_bps"],
            )
            for line in lines
        ]
    )


def replace_lines(estimate: Estimate, lines: list[dict]) -> None:
    """Replace the estimate's lines (validated dicts) and store the recomputed totals."""
    EstimateLineItem.objects.filter(estimate=estimate).delete()
    computed = []
    for position, line in enumerate(lines):
        amounts = line_math.compute_line(
            line["unit_price_paise"], line["quantity"], line["tax_rate_bps"], line["discount_bps"]
        )
        computed.append(amounts)
        EstimateLineItem.objects.create(
            workspace_id=estimate.workspace_id,
            estimate=estimate,
            item=line["item"],
            position=position,
            description=line["description"],
            quantity=line["quantity"],
            unit_price_paise=line["unit_price_paise"],
            tax_rate_bps=line["tax_rate_bps"],
            discount_bps=line["discount_bps"],
            subtotal_paise=amounts.subtotal_paise,
            discount_paise=amounts.discount_paise,
            tax_amount_paise=amounts.tax_amount_paise,
            line_total_paise=amounts.line_total_paise,
        )
    totals = line_math.sum_lines(computed)
    estimate.subtotal_paise = totals.subtotal_paise
    estimate.discount_paise = totals.discount_paise
    estimate.tax_amount_paise = totals.tax_amount_paise
    estimate.total_paise = totals.total_paise
    estimate.save(
        update_fields=[
            "subtotal_paise",
            "discount_paise",
            "tax_amount_paise",
            "total_paise",
            "updated_at",
        ]
    )


def stored_lines(estimate: Estimate) -> list[dict]:
    """The estimate's lines in the validated-dict shape replace_* functions take."""
    return [
        {
            "item": line.item,
            "description": line.description,
            "quantity": line.quantity,
            "unit_price_paise": line.unit_price_paise,
            "tax_rate_bps": line.tax_rate_bps,
            "discount_bps": line.discount_bps,
        }
        for line in estimate.line_items.select_related("item")
    ]


# --- portal tokens ----------------------------------------------------------------


def make_share_token(estimate: Estimate) -> str:
    """Signed, timestamped token carrying the estimate id plus a random nonce (valid 30
    days). The nonce makes every send a new link, so re-sending replaces the old one."""
    return portal.make_token(PORTAL_SALT, estimate.id)


def share_url(estimate: Estimate) -> str | None:
    return f"/estimate-portal/{estimate.share_token}" if estimate.share_token else None


class InvalidPortalToken(Exception):
    pass


def estimate_for_token(token: str, *, lock: bool = False) -> Estimate:
    """The estimate behind a portal token. Raises InvalidPortalToken when the signature is
    bad, older than 30 days, or no longer the estimate's current link (revoked/replaced)."""
    try:
        estimate_id = portal.object_id_for(PORTAL_SALT, token)
    except portal.InvalidToken as exc:
        raise InvalidPortalToken() from exc
    qs = Estimate.objects.select_related("workspace", "party")
    if lock:
        qs = qs.select_for_update(of=("self",))
    estimate = qs.filter(pk=estimate_id).first()
    if estimate is None or not estimate.share_token or estimate.share_token != token:
        raise InvalidPortalToken()
    return estimate


# --- transitions ------------------------------------------------------------------

BLOCKED_MESSAGES = {
    "converted": "This estimate has already been converted to an invoice.",
    "accepted": "This estimate has already been accepted.",
    "rejected": "This estimate has been rejected.",
    "expired": "This estimate has expired. Edit it (it returns to draft) to change the date.",
    "draft": "Send the estimate first.",
    "sent": "This estimate has already been sent.",
}


def require_status(estimate: Estimate, allowed: set[str]) -> str:
    """409 unless the estimate's current status is one of `allowed`."""
    current = status_of(estimate)
    if current not in allowed:
        raise Conflict(BLOCKED_MESSAGES[current])
    return current


def lock(estimate: Estimate) -> Estimate:
    return (
        Estimate.objects.select_for_update(of=("self",))
        .select_related("workspace")
        .get(pk=estimate.pk)
    )


def mark_sent(estimate: Estimate) -> Estimate:
    """draft/sent -> sent: (re)issue the portal link. Re-sending refreshes its 30 days."""
    with transaction.atomic():
        estimate = lock(estimate)
        require_status(estimate, {"draft", "sent"})
        estimate.sent_at = estimate.sent_at or timezone.now()
        estimate.share_token = make_share_token(estimate)
        estimate.save(update_fields=["sent_at", "share_token", "updated_at"])
    return estimate


def mark_accepted(estimate: Estimate) -> Estimate:
    with transaction.atomic():
        estimate = lock(estimate)
        require_status(estimate, {"sent"})
        estimate.accepted_at = timezone.now()
        estimate.save(update_fields=["accepted_at", "updated_at"])
    return estimate


def mark_rejected(estimate: Estimate) -> Estimate:
    with transaction.atomic():
        estimate = lock(estimate)
        require_status(estimate, {"sent", "expired"})
        estimate.rejected_at = timezone.now()
        estimate.save(update_fields=["rejected_at", "updated_at"])
    return estimate


class MissingParty(Exception):
    pass


class EmailNotSent(Exception):
    pass


class EmailNotConfigured(Exception):
    """Only the console backend is set up: nothing would reach the client."""


def estimate_subject(estimate: Estimate) -> str:
    ws = estimate.workspace
    return f"Estimate {estimate.estimate_number} from {ws.legal_name or ws.name}"


def send_estimate_email(estimate: Estimate, to: str) -> Estimate:
    """Email the estimate with its PDF attached (and its portal link when FRONTEND_URL is
    public); marks a draft as sent. Reuses the current link while it has ≥7 days left.
    Nothing is saved unless the email really went out: EmailNotConfigured (console
    backend) or EmailNotSent (send failed) roll everything back."""
    from apps.estimates.pdf import render_estimate_pdf
    from apps.invoices.emails import business_context, money, nice_date, pdf_filename
    from apps.workspaces.email import public_url, render_email, send_email

    with transaction.atomic():
        estimate = lock(estimate)
        require_status(estimate, {"draft", "sent", "accepted"})
        estimate.share_token = portal.fresh_token(PORTAL_SALT, estimate.share_token, estimate.id)
        estimate.sent_at = estimate.sent_at or timezone.now()
        estimate.save(update_fields=["share_token", "sent_at", "updated_at"])

        ws = estimate.workspace
        link = public_url(share_url(estimate))
        logo = (
            public_url(
                f"/api/estimate-portal/{estimate.share_token}/logo/"
                f"?v={int(ws.updated_at.timestamp())}"
            )
            if ws.logo and link
            else None
        )
        attachment_name = pdf_filename(estimate.estimate_number, "estimate")
        context = {
            "subject": estimate_subject(estimate),
            "business": business_context(ws, logo),
            "party_name": estimate.party.display_name if estimate.party else "",
            "estimate_number": estimate.estimate_number,
            "details": [
                ("Estimate number", estimate.estimate_number),
                ("Date", nice_date(estimate.estimate_date)),
                ("Valid until", nice_date(estimate.valid_until)),
                ("Total", money(estimate.total_paise, estimate.currency)),
            ],
            "notes": estimate.notes,
            "portal_url": link,
            "attachment_name": attachment_name,
        }
        html, text = render_email("estimate_sent", context)
        result = send_email(
            to,
            context["subject"],
            html,
            text,
            attachments=[(attachment_name, render_estimate_pdf(estimate), "application/pdf")],
            reply_to=ws.email or None,
        )
        if result["method"] == "console":
            raise EmailNotConfigured()  # rolls back sent_at / token changes
        if not result["sent"]:
            raise EmailNotSent()
    return estimate


def estimate_mailto(estimate: Estimate, to: str) -> str:
    """A pre-filled plain-text draft for the user's own mail app (they attach the PDF)."""
    from apps.invoices.emails import money, nice_date
    from apps.workspaces import mailto

    ws = estimate.workspace
    party = estimate.party.display_name if estimate.party else ""
    body = mailto.compose_body(
        head=[
            f"Hello{' ' + party if party else ''},",
            "",
            f"Here is estimate {estimate.estimate_number} from {ws.legal_name or ws.name}.",
        ],
        details=[
            ("Estimate number", estimate.estimate_number),
            ("Date", nice_date(estimate.estimate_date)),
            ("Valid until", nice_date(estimate.valid_until)),
            ("Total", money(estimate.total_paise, estimate.currency)),
        ],
        notes=estimate.notes,
        tail=[
            "Please find the estimate PDF attached. Reply to this email to accept it or "
            "if you have any questions.",
            "",
            *mailto.sign_off(ws),
        ],
    )
    return mailto.mailto_url(to, estimate_subject(estimate), body)


def convert_to_invoice(estimate: Estimate, user) -> Invoice:
    """draft/sent/accepted -> converted: create a confirmed incoming invoice from the
    estimate's lines (totals recomputed server-side) and link it."""
    with transaction.atomic():
        estimate = lock(estimate)
        require_status(estimate, {"draft", "sent", "accepted"})
        if estimate.party_id is None:
            raise MissingParty()
        workspace = estimate.workspace
        lines = stored_lines(estimate)
        totals = computed_totals(lines)
        invoice = Invoice.objects.create(
            workspace=workspace,
            party_id=estimate.party_id,
            direction=Invoice.Direction.INCOMING,
            invoice_number=generate_invoice_number(workspace, Invoice.Direction.INCOMING),
            invoice_date=workspace_today(workspace),
            currency=estimate.currency,
            description=estimate.notes,
            subtotal_paise=totals.subtotal_paise,
            discount_paise=totals.discount_paise,
            tax_amount_paise=totals.tax_amount_paise,
            total_paise=totals.total_paise,
            review_status=Invoice.ReviewStatus.CONFIRMED,
            created_by=user,
        )
        line_math.replace_line_items(invoice, lines)
        refresh_duplicate_flag(invoice)
        estimate.converted_invoice = invoice
        estimate.save(update_fields=["converted_invoice", "updated_at"])
    return invoice


# --- API shapes -------------------------------------------------------------------


def line_payload(line: EstimateLineItem, *, public: bool = False) -> dict:
    data = line_math.line_item_payload(line)  # same fields as an invoice line
    if public:  # the portal never exposes internal ids
        data.pop("id")
        data.pop("item_id")
    return data


def amounts_payload(estimate: Estimate) -> dict:
    return {
        "subtotal": paise_to_str(estimate.subtotal_paise),
        "discount": paise_to_str(estimate.discount_paise),
        "tax_amount": paise_to_str(estimate.tax_amount_paise),
        "total": paise_to_str(estimate.total_paise),
    }


def list_payload(estimate: Estimate, status: str) -> dict:
    party = estimate.party
    return {
        "id": str(estimate.id),
        "estimate_number": estimate.estimate_number,
        "party": (
            {"id": str(party.id), "display_name": party.display_name, "email": party.email}
            if party
            else None
        ),
        "estimate_date": estimate.estimate_date.isoformat(),
        "valid_until": estimate.valid_until.isoformat() if estimate.valid_until else None,
        "currency": estimate.currency,
        "total": paise_to_str(estimate.total_paise),
        "status": status,
        "converted_invoice_id": (
            str(estimate.converted_invoice_id) if estimate.converted_invoice_id else None
        ),
        "created_at": estimate.created_at.isoformat(),
    }


def detail_payload(estimate: Estimate) -> dict:
    data = list_payload(estimate, status_of(estimate))
    invoice = estimate.converted_invoice
    data.update(amounts_payload(estimate))
    data.update(
        {
            "notes": estimate.notes,
            "terms": estimate.terms,
            "sent_at": estimate.sent_at.isoformat() if estimate.sent_at else None,
            "accepted_at": estimate.accepted_at.isoformat() if estimate.accepted_at else None,
            "rejected_at": estimate.rejected_at.isoformat() if estimate.rejected_at else None,
            "share_url": share_url(estimate),
            "converted_invoice": (
                {"id": str(invoice.id), "invoice_number": invoice.invoice_number}
                if invoice
                else None
            ),
            "line_items": [line_payload(line) for line in estimate.line_items.all()],
            "updated_at": estimate.updated_at.isoformat(),
        }
    )
    return data


def portal_payload(estimate: Estimate) -> dict:
    """What a client sees: no internal ids, no workspace id, no user data."""
    ws = estimate.workspace
    logo = (
        f"/api/estimate-portal/{estimate.share_token}/logo/?v={int(ws.updated_at.timestamp())}"
        if ws.logo
        else None
    )
    return {
        "estimate_number": estimate.estimate_number,
        "estimate_date": estimate.estimate_date.isoformat(),
        "valid_until": estimate.valid_until.isoformat() if estimate.valid_until else None,
        "status": status_of(estimate),
        "currency": estimate.currency,
        "party_name": estimate.party.display_name if estimate.party else None,
        "business": {
            "name": ws.name,
            "legal_name": ws.legal_name,
            "address": ws.full_address,
            "gstin": ws.gstin,
            "logo_url": logo,  # served through the share token, never a workspace id
            "phone": ws.phone,
            "email": ws.email,
            "website": ws.website,
            "pan": ws.pan,
        },
        "line_items": [line_payload(line, public=True) for line in estimate.line_items.all()],
        **amounts_payload(estimate),
        "notes": estimate.notes,
        "terms": estimate.terms,
    }


def audit_snapshot(estimate: Estimate) -> dict:
    return {
        "estimate_number": estimate.estimate_number,
        "party_id": estimate.party_id,
        "estimate_date": estimate.estimate_date,
        "valid_until": estimate.valid_until,
        "currency": estimate.currency,
        "notes": estimate.notes,
        "terms": estimate.terms,
        "total": paise_to_str(estimate.total_paise),
    }
