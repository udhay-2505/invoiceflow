"""Estimate endpoints (Phase 10).

Authenticated (workspace-scoped; another workspace's estimate is 403):
    GET    /api/estimates/                ?status=&party_id=&search=&date_from=&date_to=&page=
    POST   /api/estimates/                create (a draft); totals computed server-side
    GET    /api/estimates/next-number/    preview the next auto-generated number
    GET    /api/estimates/{id}/           with line items
    PUT    /api/estimates/{id}/           partial update; 405 once converted. Editing an
                                          expired estimate returns it to draft.
    DELETE /api/estimates/{id}/           405 once accepted or converted
    POST   /api/estimates/{id}/mark-sent/      draft/sent -> sent (issues the portal link)
    POST   /api/estimates/{id}/mark-accepted/  sent -> accepted
    POST   /api/estimates/{id}/mark-rejected/  sent/expired -> rejected
    POST   /api/estimates/{id}/convert/        draft/sent/accepted -> converted (new invoice)
    POST   /api/estimates/{id}/send-email/     email the estimate (PDF attached) to the party
                                        (draft -> sent); 503 + mailto_url on the console backend
    GET    /api/estimates/{id}/mailto/         pre-filled mailto: draft + PDF URL (manual flow)
    GET    /api/estimates/{id}/pdf/

Public (no login; CSRF still required on POST):
    GET  /api/estimate-portal/{token}/           410 if the link is invalid/expired/revoked
    POST /api/estimate-portal/{token}/respond/   {"action": "accept"|"reject", "message"}

Transitions that aren't allowed from the current status are 409.
"""

from __future__ import annotations

import re

from django.db import transaction
from django.db.models import Q
from django.http import Http404, HttpResponse
from django.utils import timezone
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from apps.auth_ext.views import PublicAPIView
from apps.estimates import services
from apps.estimates.models import Estimate
from apps.estimates.pdf import render_estimate_pdf
from apps.estimates.serializers import EstimateWriteSerializer, PortalResponseSerializer
from apps.invoices.filters import parse_date_range, parse_uuid_param
from apps.invoices.numbering import generate_estimate_number, preview_estimate_number
from apps.workspaces.audit import diff, log_action
from apps.workspaces.email import (
    no_email_response,
    not_configured_response,
    send_failed_response,
)
from apps.workspaces.logo import logo_response
from apps.workspaces.mixins import WorkspaceContextMixin, WorkspaceScopeMixin
from invoiceflow.utils.exceptions import Conflict
from invoiceflow.utils.fields import paise_to_str
from invoiceflow.utils.pagination import StandardPagination
from invoiceflow.utils.views import EnvelopeMixin
from utils.status import ESTIMATE_STATUSES


def locked_response(message: str, code: str) -> Response:
    """405: the estimate can no longer be changed this way."""
    return Response(
        {"error": {"message": message, "code": code}},
        status=status.HTTP_405_METHOD_NOT_ALLOWED,
    )


def gone_response() -> Response:
    return Response(
        {
            "error": {
                "message": "This link is invalid or has expired. Ask the sender for a new one.",
                "code": "link_expired",
            }
        },
        status=status.HTTP_410_GONE,
    )


def line_summary(estimate: Estimate) -> list[dict]:
    return [
        {
            "description": line.description,
            "quantity": str(line.quantity),
            "unit_price": paise_to_str(line.unit_price_paise),
            "tax_rate_bps": line.tax_rate_bps,
            "discount_bps": line.discount_bps,
            "line_total": paise_to_str(line.line_total_paise),
        }
        for line in estimate.line_items.all()
    ]


class EstimateViewSet(
    EnvelopeMixin,
    WorkspaceScopeMixin,
    WorkspaceContextMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    queryset = Estimate.objects.select_related("party", "converted_invoice", "workspace")
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "put", "delete", "head", "options"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action != "list":
            return qs
        workspace = self.get_workspace()
        params = self.request.query_params
        qs = services.annotate_status(qs, workspace)

        wanted = params.get("status", "").strip()
        if wanted:
            if wanted not in ESTIMATE_STATUSES:
                raise ValidationError(
                    {"status": [f"Must be one of {', '.join(ESTIMATE_STATUSES)}."]}
                )
            qs = qs.filter(status=wanted)
        party_id = parse_uuid_param(params, "party_id")
        if party_id:
            qs = qs.filter(party_id=party_id)
        search = params.get("search", "").strip()
        if search:
            qs = qs.filter(
                Q(estimate_number__icontains=search) | Q(party__display_name__icontains=search)
            )
        date_from, date_to = parse_date_range(params)
        if date_from:
            qs = qs.filter(estimate_date__gte=date_from)
        if date_to:
            qs = qs.filter(estimate_date__lte=date_to)
        return qs.order_by("-estimate_date", "-created_at", "id")

    def list(self, request: Request, *args, **kwargs) -> Response:
        page = self.paginate_queryset(self.get_queryset())
        return self.get_paginated_response(
            [services.list_payload(estimate, estimate.status) for estimate in page]
        )

    def retrieve(self, request: Request, pk=None) -> Response:
        return Response(services.detail_payload(self.get_object()))

    def _detail(self, estimate: Estimate) -> dict:
        return services.detail_payload(self.get_queryset().get(pk=estimate.pk))

    # --- create / update / delete ----------------------------------------------------

    def create(self, request: Request) -> Response:
        workspace = self.get_workspace()
        serializer = EstimateWriteSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            estimate = Estimate.objects.create(
                workspace=workspace,
                party_id=data.get("party_id"),
                estimate_number=data.get("estimate_number") or generate_estimate_number(workspace),
                estimate_date=data["estimate_date"],
                valid_until=data.get("valid_until"),
                currency=data.get("currency", "INR"),
                notes=data.get("notes", ""),
                terms=data.get("terms", ""),
            )
            services.replace_lines(estimate, data["line_items"])
        log_action(request, estimate, "created", services.audit_snapshot(estimate))
        return Response(self._detail(estimate), status=status.HTTP_201_CREATED)

    def update(self, request: Request, pk=None) -> Response:
        with transaction.atomic():
            estimate = services.lock(self.get_object())
            current = services.status_of(estimate)
            if current == "converted":
                return locked_response(
                    "This estimate has been converted to an invoice and can't be edited.",
                    "estimate_is_converted",
                )
            serializer = EstimateWriteSerializer(
                estimate,
                data=request.data,
                partial=True,
                context=self.get_serializer_context(),
            )
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
            before = services.audit_snapshot(estimate)
            before_lines = line_summary(estimate)

            for field in ("party_id", "estimate_number", "estimate_date", "valid_until"):
                if field in data:
                    setattr(estimate, field, data[field])
            for field in ("currency", "notes", "terms"):
                if field in data:
                    setattr(estimate, field, data[field])
            reset = current == "expired"
            if reset:
                # Editing an expired estimate starts it over as a draft; the old link dies.
                estimate.sent_at = None
                estimate.share_token = ""
            estimate.save()
            if "line_items" in data:
                services.replace_lines(estimate, data["line_items"])

        changes = diff(before, services.audit_snapshot(estimate))
        after_lines = line_summary(estimate)
        if after_lines != before_lines:
            changes["line_items"] = {"before": before_lines, "after": after_lines}
        if reset:
            changes["reset_to_draft"] = True
        if changes:
            log_action(request, estimate, "updated", changes)
        return Response(self._detail(estimate))

    def destroy(self, request: Request, pk=None) -> Response:
        estimate = self.get_object()
        current = services.status_of(estimate)
        if current in ("accepted", "converted"):
            return locked_response(
                f"An {current} estimate can't be deleted.", "estimate_cannot_be_deleted"
            )
        estimate_id, snapshot = estimate.pk, services.audit_snapshot(estimate)
        snapshot["status"] = current
        estimate.delete()
        log_action(
            request, estimate, "deleted", snapshot, entity_type="estimate", entity_id=estimate_id
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    # --- numbering / actions ---------------------------------------------------------

    @action(detail=False, methods=["get"], url_path="next-number")
    def next_number(self, request: Request) -> Response:
        return Response({"estimate_number": preview_estimate_number(self.get_workspace())})

    @action(detail=True, methods=["post"], url_path="mark-sent")
    def mark_sent(self, request: Request, pk=None) -> Response:
        estimate = services.mark_sent(self.get_object())
        log_action(request, estimate, "sent")  # never the token itself
        return Response(
            {"share_url": services.share_url(estimate), "estimate": self._detail(estimate)}
        )

    @action(detail=True, methods=["post"], url_path="mark-accepted")
    def mark_accepted(self, request: Request, pk=None) -> Response:
        estimate = services.mark_accepted(self.get_object())
        log_action(request, estimate, "accepted", {"via": "app"})
        return Response(self._detail(estimate))

    @action(detail=True, methods=["post"], url_path="mark-rejected")
    def mark_rejected(self, request: Request, pk=None) -> Response:
        estimate = services.mark_rejected(self.get_object())
        log_action(request, estimate, "rejected", {"via": "app"})
        return Response(self._detail(estimate))

    @action(detail=True, methods=["post"], url_path="send-email")
    def send_email(self, request: Request, pk=None) -> Response:
        estimate = self.get_object()
        to = (estimate.party.email if estimate.party else "").strip()
        if not to:
            return no_email_response("this estimate's party")
        try:
            estimate = services.send_estimate_email(estimate, to)
        except services.EmailNotConfigured:
            # Only printed to the terminal: not "sent", nothing recorded or changed.
            return not_configured_response(services.estimate_mailto(estimate, to))
        except services.EmailNotSent:
            return send_failed_response()
        log_action(request, estimate, "emailed", {"to": to})
        return Response({"sent_to": to, "sent_at": timezone.now().isoformat()})

    @action(detail=True, methods=["get"])
    def mailto(self, request: Request, pk=None) -> Response:
        """A pre-filled draft for the user's own mail app + the PDF to attach."""
        estimate = self.get_object()
        if services.status_of(estimate) == "converted":
            raise Conflict(services.BLOCKED_MESSAGES["converted"])
        to = (estimate.party.email if estimate.party else "").strip()
        if not to:
            return no_email_response("this estimate's party")
        return Response(
            {
                "mailto_url": services.estimate_mailto(estimate, to),
                "pdf_url": f"/api/estimates/{estimate.pk}/pdf/",
                "party_email": to,
                "estimate_number": estimate.estimate_number,
            }
        )

    @action(detail=True, methods=["post"])
    def convert(self, request: Request, pk=None) -> Response:
        estimate = self.get_object()
        try:
            invoice = services.convert_to_invoice(estimate, request.user)
        except services.MissingParty as exc:
            raise ValidationError(
                {"party_id": ["Choose a party for this estimate before converting it."]}
            ) from exc
        log_action(
            request,
            estimate,
            "converted",
            {"invoice_id": invoice.id, "invoice_number": invoice.invoice_number},
        )
        log_action(
            request,
            invoice,
            "created",
            {
                "source": "estimate",
                "estimate_id": estimate.id,
                "estimate_number": estimate.estimate_number,
                "invoice_number": invoice.invoice_number,
                "total": paise_to_str(invoice.total_paise),
            },
        )
        return Response(
            {"invoice_id": str(invoice.id), "invoice_number": invoice.invoice_number},
            status=status.HTTP_201_CREATED,
        )

    @action(detail=True, methods=["get"])
    def pdf(self, request: Request, pk=None) -> HttpResponse:
        estimate = self.get_object()
        content = render_estimate_pdf(estimate)
        safe_name = re.sub(r"[^A-Za-z0-9._-]+", "-", estimate.estimate_number).strip("-")
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="estimate-{safe_name}.pdf"'
        response["Cache-Control"] = "private, no-store"
        return response


# --- public portal ----------------------------------------------------------------


class EstimatePortalView(PublicAPIView):
    def get(self, request: Request, token: str) -> Response:
        try:
            estimate = services.estimate_for_token(token)
        except services.InvalidPortalToken:
            return gone_response()
        response = Response({"data": services.portal_payload(estimate)})
        response["Cache-Control"] = "private, no-store"
        return response


class EstimatePortalLogoView(PublicAPIView):
    """GET /api/estimate-portal/{token}/logo/ — the sender's logo, for the portal page."""

    def get(self, request: Request, token: str):
        try:
            estimate = services.estimate_for_token(token)
        except services.InvalidPortalToken:
            return gone_response()
        response = logo_response(estimate.workspace)
        if response is None:
            raise Http404()
        return response


class EstimatePortalRespondView(PublicAPIView):
    def post(self, request: Request, token: str) -> Response:
        serializer = PortalResponseSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        choice = serializer.validated_data["action"]
        message = serializer.validated_data["message"]
        with transaction.atomic():
            try:
                estimate = services.estimate_for_token(token, lock=True)
            except services.InvalidPortalToken:
                return gone_response()
            current = services.status_of(estimate)
            if current not in ("draft", "sent"):
                raise Conflict(services.BLOCKED_MESSAGES[current])
            if choice == "accept":
                estimate.accepted_at = timezone.now()
                estimate.save(update_fields=["accepted_at", "updated_at"])
            else:
                estimate.rejected_at = timezone.now()
                estimate.save(update_fields=["rejected_at", "updated_at"])
        new_status = "accepted" if choice == "accept" else "rejected"
        log_action(
            request,
            estimate,
            new_status,
            {"via": "portal", "action": choice, "client_message": message},
            workspace=estimate.workspace,
        )
        return Response({"data": {"status": new_status}})
