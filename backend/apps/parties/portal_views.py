"""Client portal + reminder unsubscribe (Phase 13).

Authenticated (workspace-scoped):
    POST   /api/workspace/client-portal/generate/      {"party_id"} -> {"portal_url"}; replaces
                                                       any previous link
    DELETE /api/workspace/client-portal/{party_id}/     revoke the link (204)

Public (no login; never exposes internal ids):
    GET /api/client-portal/{token}/                          the party's receivables + summary
    GET /api/client-portal/{token}/invoices/{invoice_number}/  one invoice (same shape as the
                                                             invoice portal)
    GET /api/client-portal/{token}/logo/                     the sender's logo
    GET /api/unsubscribe/{token}/                            stop payment reminders (idempotent)

Invalid, expired, replaced or revoked portal links are 410. A bad unsubscribe link is 400.
"""

from __future__ import annotations

from uuid import UUID

from django.db import transaction
from django.db.models import Sum
from django.http import Http404
from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.auth_ext.views import PublicAPIView
from apps.invoices import portal as invoice_portal
from apps.invoices.models import Invoice
from apps.invoices.services import annotate_status
from apps.parties import links
from apps.parties.models import Party
from apps.workspaces.audit import log_action
from apps.workspaces.logo import logo_response
from apps.workspaces.mixins import WorkspaceScopeMixin, get_in_workspace_or_403
from apps.workspaces.portal import link_error_response
from invoiceflow.utils.fields import paise_to_str
from invoiceflow.utils.views import EnvelopeMixin

MAX_PORTAL_INVOICES = 200


def gone(exc=None) -> Response:
    return link_error_response(exc)


def portal_invoices(party: Party):
    """What a client portal shows: the receivables issued to this party (confirmed,
    not archived), with derived status annotations."""
    qs = Invoice.objects.filter(
        workspace=party.workspace,
        party=party,
        review_status=Invoice.ReviewStatus.CONFIRMED,
        is_archived=False,
        direction=Invoice.Direction.INCOMING,
    ).select_related("workspace", "party")
    return annotate_status(qs, party.workspace)


def portal_logo_url(party: Party) -> str | None:
    ws = party.workspace
    if not ws.logo:
        return None
    return f"/api/client-portal/{party.portal_token}/logo/?v={int(ws.updated_at.timestamp())}"


def _fresh_invoice_link(invoice: Invoice) -> str:
    with transaction.atomic():
        locked = Invoice.objects.select_for_update().get(pk=invoice.pk)
        invoice_portal.ensure_share_token(locked)
    return f"/invoice-portal/{locked.share_token}"


# --- authenticated: generate / revoke ---------------------------------------------


class ClientPortalGenerateView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    def post(self, request: Request) -> Response:
        try:
            party_id = UUID(str(request.data.get("party_id") or ""))
        except ValueError as exc:
            raise ValidationError({"party_id": ["Choose a party."]}) from exc
        try:  # another workspace's party is 403 (WorkspaceScopeError)
            party = get_in_workspace_or_403(Party.objects.all(), party_id, self.get_workspace())
        except Party.DoesNotExist as exc:
            raise ValidationError({"party_id": ["Unknown party."]}) from exc
        replaced = bool(party.portal_token)
        party = links.generate_portal_link(party)
        log_action(request, party, "portal_link_created", {"replaced_previous": replaced})
        return Response(
            {
                "portal_url": links.portal_path(party),
                "created_at": party.portal_token_created_at.isoformat(),
            },
            status=status.HTTP_201_CREATED,
        )


class ClientPortalRevokeView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    def delete(self, request: Request, party_id) -> Response:
        party = get_in_workspace_or_403(Party.objects.all(), party_id, self.get_workspace())
        if links.revoke_portal_link(party):
            log_action(request, party, "portal_link_revoked")
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- public ------------------------------------------------------------------------


class ClientPortalView(PublicAPIView):
    throttle_scope = "portal"

    def get(self, request: Request, token: str):
        try:
            party = links.party_for_portal_token(token)
        except links.InvalidLink as exc:
            return gone(exc)
        invoices = portal_invoices(party)
        totals = invoices.aggregate(
            invoiced=Sum("total_paise"),
            paid=Sum("amount_paid_paise"),
            outstanding=Sum("outstanding_paise"),
        )
        overdue_count = invoices.filter(timing_status="overdue").count()
        rows = []
        for invoice in invoices.order_by("-invoice_date", "-created_at")[:MAX_PORTAL_INVOICES]:
            rows.append(
                {
                    "invoice_number": invoice.invoice_number,
                    "invoice_date": invoice.invoice_date.isoformat()
                    if invoice.invoice_date
                    else None,
                    "due_date": invoice.due_date.isoformat() if invoice.due_date else None,
                    "currency": invoice.currency,
                    "total": paise_to_str(invoice.total_paise),
                    "outstanding": paise_to_str(invoice.outstanding_paise),
                    "payment_status": invoice.payment_status,
                    "timing_status": invoice.timing_status,
                    "portal_url": _fresh_invoice_link(invoice),
                }
            )
        response = Response(
            {
                "data": {
                    "party_name": party.display_name,
                    "workspace": invoice_portal.workspace_public(
                        party.workspace, portal_logo_url(party)
                    ),
                    "summary": {
                        "total_invoiced": paise_to_str(int(totals["invoiced"] or 0)),
                        "total_paid": paise_to_str(int(totals["paid"] or 0)),
                        "outstanding": paise_to_str(int(totals["outstanding"] or 0)),
                        "overdue_count": overdue_count,
                    },
                    "invoices": rows,
                }
            }
        )
        response["Cache-Control"] = "private, no-store"
        return response


class ClientPortalInvoiceView(PublicAPIView):
    throttle_scope = "portal"

    def get(self, request: Request, token: str, invoice_number: str):
        try:
            party = links.party_for_portal_token(token)
        except links.InvalidLink as exc:
            return gone(exc)
        # Numbers can repeat: the most recent invoice with that number wins.
        invoice = (
            portal_invoices(party)
            .filter(invoice_number=invoice_number)
            .order_by("-invoice_date", "-created_at")
            .first()
        )
        if invoice is None:
            return Response(
                {"error": {"message": "Invoice not found.", "code": "not_found"}},
                status=status.HTTP_404_NOT_FOUND,
            )
        _fresh_invoice_link(invoice)
        invoice = (
            Invoice.objects.select_related("workspace", "party")
            .prefetch_related("line_items", "payments")
            .get(pk=invoice.pk)
        )
        data = invoice_portal.payload(invoice)
        data["invoice"]["portal_url"] = f"/invoice-portal/{invoice.share_token}"
        response = Response({"data": data})
        response["Cache-Control"] = "private, no-store"
        return response


class ClientPortalLogoView(PublicAPIView):
    throttle_scope = "portal"

    def get(self, request: Request, token: str):
        try:
            party = links.party_for_portal_token(token)
        except links.InvalidLink as exc:
            return gone(exc)
        response = logo_response(party.workspace)
        if response is None:
            raise Http404()
        return response


class UnsubscribeView(PublicAPIView):
    """GET /api/unsubscribe/{token}/ — called by the /unsubscribe page's script, not by the
    email link itself, so mail scanners that prefetch links don't unsubscribe anyone."""

    throttle_scope = "portal"

    def get(self, request: Request, token: str):
        try:
            party = links.party_for_unsubscribe(token)
        except links.ExpiredUnsubscribe as exc:
            ws = exc.party.workspace if exc.party else None
            return Response(
                {
                    "error": {
                        "message": "This unsubscribe link has expired.",
                        "code": "link_expired",
                    },
                    "workspace_name": ws.name if ws else None,
                    "workspace_email": (ws.email or None) if ws else None,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        except links.InvalidLink:
            return Response(
                {"error": {"message": "This unsubscribe link is invalid.", "code": "invalid_link"}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        party, changed = links.opt_out(party)
        if changed:
            log_action(
                request,
                party,
                "reminders_opted_out",
                {"via": "unsubscribe_link"},
                workspace=party.workspace,
            )
        ws = party.workspace
        return Response(
            {
                "data": {
                    "message": "You have been unsubscribed from payment reminders.",
                    "workspace_name": ws.legal_name or ws.name,
                    "workspace_email": ws.email or None,
                }
            }
        )
