"""GET /api/audit-log/ — read-only, workspace-scoped audit trail.

Newest first, paginated: ?page= (50 per page; ?page_size= up to 200).
Filters: ?entity_type=&entity_id=&action=&from_date=&to_date= (dates YYYY-MM-DD, inclusive,
in the workspace's timezone)

Payment entries also carry "invoice_id" (the payment's invoice, or the one recorded in the
entry if the payment has since been deleted) so the UI can link to it; null otherwise.
There is deliberately no create/update/delete endpoint.

Response (DRF's page-number shape, not the project's {"data", "meta"} envelope):
    {"count": N, "next": url | null, "previous": url | null, "results": [...]}
"""

from datetime import datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import transaction
from django.http import Http404
from rest_framework import mixins, status, viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.invoices.filters import parse_date_range
from apps.payments.models import Payment
from apps.workspaces import logo as logo_service
from apps.workspaces.audit import diff, log_action
from apps.workspaces.membership import WRITE_ROLES
from apps.workspaces.mixins import WorkspaceContextMixin, WorkspaceScopeMixin
from apps.workspaces.models import AuditLog, RecurringCashItem, Workspace, WorkspaceTaxRate
from apps.workspaces.serializers import (
    OpeningBalanceSerializer,
    RecurringCashItemSerializer,
    TaxRateSerializer,
    WorkspaceSettingsSerializer,
    logo_url,
    opening_balance_payload,
    settings_snapshot,
)
from apps.workspaces.services import set_default_tax_rate
from invoiceflow.utils.exceptions import Conflict
from invoiceflow.utils.pagination import StandardPagination
from invoiceflow.utils.views import EnvelopeMixin
from utils.dates import today_in_tz


class AuditLogPagination(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200

    def get_paginated_response(self, data) -> Response:
        response = super().get_paginated_response(data)
        response.enveloped = True  # keep DRF's {count, next, previous, results} as-is
        return response


def payment_invoice_ids(entries) -> dict:
    """{payment entity_id: invoice_id} for the payment entries on this page (one query)."""
    payment_ids = [e.entity_id for e in entries if e.entity_type == "payment"]
    if not payment_ids:
        return {}
    return dict(Payment.objects.filter(pk__in=payment_ids).values_list("pk", "invoice_id"))


def linked_invoice_id(entry: AuditLog, payment_invoices: dict) -> str | None:
    if entry.entity_type != "payment":
        return None
    invoice_id = payment_invoices.get(entry.entity_id)
    if invoice_id is None and isinstance(entry.changes, dict):
        invoice_id = entry.changes.get("invoice_id")  # recorded when the payment was deleted
    return str(invoice_id) if invoice_id else None


def entry_payload(entry: AuditLog, payment_invoices: dict) -> dict:
    return {
        "id": str(entry.id),
        "entity_type": entry.entity_type,
        "entity_id": str(entry.entity_id),
        "action": entry.action,
        "actor_name": entry.actor.name if entry.actor else "System",
        "changes": entry.changes,
        "created_at": entry.created_at.isoformat(),
        "invoice_id": linked_invoice_id(entry, payment_invoices),
    }


class AuditLogView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    # Audit entries include other users' activity (e.g. login IPs): owner/admin only.
    required_roles = WRITE_ROLES

    def get(self, request: Request) -> Response:
        params = request.query_params
        qs = AuditLog.objects.filter(workspace=self.get_workspace()).select_related("actor")
        entity_type = params.get("entity_type", "").strip()
        if entity_type:
            qs = qs.filter(entity_type=entity_type)
        entity_id = params.get("entity_id", "").strip()
        if entity_id:
            try:
                qs = qs.filter(entity_id=UUID(entity_id))
            except ValueError as exc:
                raise ValidationError({"entity_id": ["Must be a valid id."]}) from exc
        action = params.get("action", "").strip()
        if action:
            if len(action) > 50:
                raise ValidationError({"action": ["Unknown action."]})
            qs = qs.filter(action=action)
        from_date, to_date = parse_date_range(params, "from_date", "to_date")
        if from_date or to_date:
            # Whole days in the workspace's timezone: [from_date 00:00, to_date + 1 day 00:00).
            tz = ZoneInfo(self.get_workspace().timezone)
            if from_date:
                qs = qs.filter(created_at__gte=datetime.combine(from_date, time.min, tzinfo=tz))
            if to_date:
                end = datetime.combine(to_date + timedelta(days=1), time.min, tzinfo=tz)
                qs = qs.filter(created_at__lt=end)

        paginator = AuditLogPagination()
        page = paginator.paginate_queryset(qs.order_by("-created_at", "-id"), request, view=self)
        payment_invoices = payment_invoice_ids(page)
        return paginator.get_paginated_response(
            [entry_payload(entry, payment_invoices) for entry in page]
        )


# --- workspace settings (Phase 11) ---------------------------------------------------


class WorkspaceSettingsView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    """GET/PUT /api/workspace/settings/ — always the caller's own workspace (there is no id
    in the URL, so another workspace's settings can't be addressed at all)."""

    def get(self, request: Request) -> Response:
        workspace = Workspace.objects.get(pk=self.get_workspace().pk)
        return Response(WorkspaceSettingsSerializer(workspace).data)

    def put(self, request: Request) -> Response:
        with transaction.atomic():
            workspace = Workspace.objects.select_for_update().get(pk=self.get_workspace().pk)
            before = settings_snapshot(workspace)
            serializer = WorkspaceSettingsSerializer(workspace, data=request.data, partial=True)
            serializer.is_valid(raise_exception=True)
            workspace = serializer.save()
            if before["default_tax_rate_bps"] != workspace.default_tax_rate_bps:
                rates = WorkspaceTaxRate.objects.filter(
                    workspace=workspace, is_active=True, rate_bps=workspace.default_tax_rate_bps
                )
                set_default_tax_rate(workspace, rates.order_by("-is_default", "name").first())
        changes = diff(before, settings_snapshot(workspace))
        if changes:
            log_action(request, workspace, "updated", changes)
        return Response(WorkspaceSettingsSerializer(workspace).data)


class WorkspaceLogoView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    """POST (multipart field "logo") / DELETE /api/workspace/logo/"""

    parser_classes = [MultiPartParser]

    def post(self, request: Request) -> Response:
        upload = request.FILES.get("logo")
        try:
            mime = logo_service.validate_logo(upload)
        except logo_service.LogoRejected as exc:
            raise ValidationError({"logo": [str(exc)]}) from exc
        workspace = logo_service.replace_logo(self.get_workspace(), upload, mime)
        log_action(request, workspace, "updated", {"logo": "uploaded"})
        return Response({"logo_url": logo_url(workspace)}, status=status.HTTP_201_CREATED)

    def delete(self, request: Request) -> Response:
        workspace = self.get_workspace()
        if logo_service.remove_logo(workspace):
            log_action(request, workspace, "updated", {"logo": "removed"})
        return Response(status=status.HTTP_204_NO_CONTENT)


class WorkspaceLogoServeView(WorkspaceScopeMixin, APIView):
    """GET /api/workspace/logo/serve/ — the caller's own logo (login required; the public
    portal serves the logo through its token, and PDFs read the file directly)."""

    def get(self, request: Request):
        workspace = Workspace.objects.get(pk=self.get_workspace().pk)
        response = logo_service.logo_response(workspace)
        if response is None:
            raise Http404()
        return response


class TaxRateViewSet(
    EnvelopeMixin,
    WorkspaceScopeMixin,
    WorkspaceContextMixin,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.RetrieveModelMixin,
    mixins.UpdateModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET    /api/workspace/tax-rates/        active rates (?include_inactive=true: all)
    POST   /api/workspace/tax-rates/        {name, rate_bps, is_default?}
    PUT    /api/workspace/tax-rates/{id}/   partial; is_default=true makes it the default;
                                            is_active=true restores a removed rate
    DELETE /api/workspace/tax-rates/{id}/   soft delete; 409 for the default rate
    """

    serializer_class = TaxRateSerializer
    queryset = WorkspaceTaxRate.objects.all()
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "put", "delete", "head", "options"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "list":
            if self.request.query_params.get("include_inactive", "").lower() not in ("true", "1"):
                qs = qs.filter(is_active=True)
            return qs.order_by("rate_bps", "name", "id")
        return qs

    def update(self, request: Request, *args, **kwargs) -> Response:
        kwargs["partial"] = True
        return super().update(request, *args, **kwargs)

    def _snapshot(self, rate: WorkspaceTaxRate) -> dict:
        return {
            "name": rate.name,
            "rate_bps": rate.rate_bps,
            "is_default": rate.is_default,
            "is_active": rate.is_active,
        }

    @transaction.atomic
    def perform_create(self, serializer):
        workspace = self.get_workspace()
        make_default = serializer.validated_data.pop("is_default", False)
        rate = serializer.save(workspace=workspace, is_default=False, is_active=True)
        if make_default:
            set_default_tax_rate(Workspace.objects.select_for_update().get(pk=workspace.pk), rate)
        log_action(self.request, rate, "created", self._snapshot(rate))

    @transaction.atomic
    def perform_update(self, serializer):
        rate = serializer.instance
        before = self._snapshot(rate)
        make_default = serializer.validated_data.pop("is_default", None)
        if rate.is_default and serializer.validated_data.get("is_active") is False:
            raise Conflict(
                "The default tax rate can't be deactivated. Choose another default first."
            )
        rate = serializer.save()
        workspace = Workspace.objects.select_for_update().get(pk=rate.workspace_id)
        if make_default:
            if not rate.is_active:
                raise Conflict("Activate this rate before making it the default.")
            set_default_tax_rate(workspace, rate)
        elif rate.is_default and workspace.default_tax_rate_bps != rate.rate_bps:
            set_default_tax_rate(workspace, rate)  # keep the workspace mirror in sync
        rate.refresh_from_db()
        changes = diff(before, self._snapshot(rate))
        if changes:
            log_action(self.request, rate, "updated", changes)

    def destroy(self, request: Request, *args, **kwargs) -> Response:
        rate = self.get_object()
        if rate.is_default:
            raise Conflict("The default tax rate can't be deleted. Choose another default first.")
        if rate.is_active:
            rate.is_active = False
            rate.save(update_fields=["is_active", "updated_at"])
            log_action(request, rate, "deleted", {"name": rate.name, "rate_bps": rate.rate_bps})
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- Cash flow forecast settings (Phase 17B) ---------------------------------------------


class OpeningBalanceView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    """
    GET  /api/workspace/opening-balance/   {balance_paise, balance, updated_at | null}
    POST /api/workspace/opening-balance/   {balance: "150000.00", as_of_date?: YYYY-MM-DD}
         balance may be negative (overdraft); as_of_date defaults to today and can't be
         in the future. Owner/admin only (global role permission).
    """

    def get(self, request: Request) -> Response:
        return Response(opening_balance_payload(self.get_workspace()))

    @transaction.atomic
    def post(self, request: Request) -> Response:
        workspace = Workspace.objects.select_for_update().get(pk=self.get_workspace().pk)
        serializer = OpeningBalanceSerializer(data=request.data, context={"workspace": workspace})
        serializer.is_valid(raise_exception=True)
        before = opening_balance_payload(workspace)
        workspace.opening_cash_balance_paise = serializer.validated_data["balance"]
        workspace.opening_cash_balance_updated_at = serializer.validated_data.get(
            "as_of_date"
        ) or today_in_tz(workspace.timezone)
        workspace.save(
            update_fields=[
                "opening_cash_balance_paise",
                "opening_cash_balance_updated_at",
                "updated_at",
            ]
        )
        after = opening_balance_payload(workspace)
        log_action(request, workspace, "opening_balance_updated", diff(before, after))
        return Response(after)


class RecurringCashItemViewSet(
    EnvelopeMixin,
    WorkspaceScopeMixin,
    mixins.ListModelMixin,
    mixins.CreateModelMixin,
    mixins.UpdateModelMixin,
    mixins.DestroyModelMixin,
    viewsets.GenericViewSet,
):
    """
    GET    /api/workspace/recurring-items/        active items (?include_inactive=true: all)
    POST   /api/workspace/recurring-items/        {label, amount, direction, frequency,
                                                   day_of_month}
    PATCH  /api/workspace/recurring-items/{id}/   partial update (is_active=false pauses it)
    DELETE /api/workspace/recurring-items/{id}/   hard delete (config data, not a record)
    Every change is audit-logged. Reads: any role; writes: owner/admin.
    """

    serializer_class = RecurringCashItemSerializer
    queryset = RecurringCashItem.objects.all()
    pagination_class = None  # a short config list
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action == "list":
            if self.request.query_params.get("include_inactive", "").lower() not in ("true", "1"):
                qs = qs.filter(is_active=True)
        return qs.order_by("label", "id")

    @staticmethod
    def _snapshot(item: RecurringCashItem) -> dict:
        return {
            "label": item.label,
            "amount_paise": item.amount_paise,
            "direction": item.direction,
            "frequency": item.frequency,
            "day_of_month": item.day_of_month,
            "is_active": item.is_active,
        }

    def perform_create(self, serializer):
        item = serializer.save(workspace=self.get_workspace())
        log_action(self.request, item, "created", self._snapshot(item))

    def perform_update(self, serializer):
        before = self._snapshot(serializer.instance)
        item = serializer.save()
        changes = diff(before, self._snapshot(item))
        if changes:
            log_action(self.request, item, "updated", changes)

    def perform_destroy(self, instance):
        snapshot = self._snapshot(instance)
        entity_id = instance.id
        instance.delete()
        log_action(
            self.request,
            None,
            "deleted",
            snapshot,
            entity_type="recurring_cash_item",
            entity_id=entity_id,
        )
