"""Recurring invoice endpoints. Every queryset is scoped by WorkspaceScopeMixin.

    GET    /api/recurring-invoices/                   ?status=active|paused|ended &page=
    POST   /api/recurring-invoices/                   create with line items
    GET    /api/recurring-invoices/{id}/              with line items
    PATCH  /api/recurring-invoices/{id}/              partial update; {"is_active": false}
                                                      pauses, {"is_active": true} resumes
    DELETE /api/recurring-invoices/{id}/              the schedule only: invoices it already
                                                      generated are kept
    GET    /api/recurring-invoices/pending-invoices/  generated invoices waiting for review

next_date is set by the server: on create, and whenever the start date or frequency
changes, a paused schedule is resumed or an ended one gets a new end date, it becomes the
first occurrence from today on (occurrences missed while paused are skipped, never
back-filled). Invoices themselves are generated daily by
`python manage.py generate_recurring_invoices`.
Writes need owner/admin (WorkspaceRolePermission); another workspace's schedule is 403.
"""

from __future__ import annotations

from django.db import transaction
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response

from apps.invoices import recurring as service
from apps.invoices.models import RecurringInvoice
from apps.invoices.serializers import RecurringInvoiceWriteSerializer
from apps.workspaces.audit import diff, log_action
from apps.workspaces.mixins import WorkspaceContextMixin, WorkspaceScopeMixin
from invoiceflow.utils.fields import paise_to_str
from invoiceflow.utils.pagination import StandardPagination
from invoiceflow.utils.views import EnvelopeMixin

STATUSES = ("active", "paused", "ended")
PENDING_LIMIT = 100
# Changing any of these moves next_date to the first occurrence from today on.
RESCHEDULING_FIELDS = ("start_date", "frequency")


def line_summary(recurring: RecurringInvoice) -> list[dict]:
    return [
        {
            key: line[key]
            for key in (
                "description",
                "quantity",
                "unit_price",
                "tax_rate_bps",
                "discount_bps",
                "hsn_sac_code",
                "tax_type",
            )
        }
        for line in (service.line_payload(line) for line in recurring.line_items.all())
    ]


class RecurringInvoiceViewSet(
    EnvelopeMixin,
    WorkspaceScopeMixin,
    WorkspaceContextMixin,
    mixins.ListModelMixin,
    viewsets.GenericViewSet,
):
    queryset = RecurringInvoice.objects.select_related("party", "workspace").prefetch_related(
        "line_items"
    )
    pagination_class = StandardPagination
    http_method_names = ["get", "post", "patch", "delete", "head", "options"]

    def get_queryset(self):
        qs = super().get_queryset()
        if self.action != "list":
            return qs
        return qs.order_by("next_date", "created_at", "id")

    def list(self, request: Request, *args, **kwargs) -> Response:
        wanted = request.query_params.get("status", "").strip()
        if wanted and wanted not in STATUSES:
            raise ValidationError({"status": [f"Must be one of {', '.join(STATUSES)}."]})
        schedules = list(self.get_queryset())
        if wanted:
            # Status is derived per schedule; a workspace has few schedules, so filter here.
            schedules = [s for s in schedules if service.status_of(s) == wanted]
        page = self.paginate_queryset(schedules)
        return self.get_paginated_response([service.payload(s, include_lines=False) for s in page])

    def retrieve(self, request: Request, pk=None) -> Response:
        return Response(service.payload(self.get_object()))

    def _detail(self, pk) -> dict:
        return service.payload(self.get_queryset().get(pk=pk))

    def create(self, request: Request) -> Response:
        workspace = self.get_workspace()
        serializer = RecurringInvoiceWriteSerializer(
            data=request.data, context=self.get_serializer_context()
        )
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        with transaction.atomic():
            recurring = RecurringInvoice(
                workspace=workspace,
                party_id=data["party_id"],
                direction=data["direction"],
                frequency=data["frequency"],
                start_date=data["start_date"],
                end_date=data.get("end_date"),
                is_active=data.get("is_active", True),
                description=data.get("description", ""),
                currency=data.get("currency", "INR"),
                created_by=request.user,
            )
            recurring.next_date = service.resume_date(recurring)
            recurring.save()
            service.replace_lines(recurring, data["line_items"])
        log_action(
            request,
            recurring,
            "created",
            {**service.audit_snapshot(recurring), "line_count": len(data["line_items"])},
        )
        return Response(self._detail(recurring.pk), status=status.HTTP_201_CREATED)

    def partial_update(self, request: Request, pk=None) -> Response:
        with transaction.atomic():
            # Same row lock the generator takes, so a run can't generate mid-edit.
            recurring = (
                RecurringInvoice.objects.select_for_update(of=("self",))
                .select_related("workspace")
                .get(pk=self.get_object().pk)
            )
            serializer = RecurringInvoiceWriteSerializer(
                recurring, data=request.data, partial=True, context=self.get_serializer_context()
            )
            serializer.is_valid(raise_exception=True)
            data = serializer.validated_data
            before = service.audit_snapshot(recurring)
            before_lines = line_summary(recurring)
            resuming = data.get("is_active") is True and not recurring.is_active
            # Extending an ended schedule restarts it from today, like resuming.
            reopening = "end_date" in data and service.status_of(recurring) == "ended"
            rescheduling = any(
                field in data and data[field] != getattr(recurring, field)
                for field in RESCHEDULING_FIELDS
            )

            for field in (
                "party_id",
                "direction",
                "frequency",
                "start_date",
                "end_date",
                "is_active",
                "description",
                "currency",
            ):
                if field in data:
                    setattr(recurring, field, data[field])
            if resuming or rescheduling or reopening:
                recurring.next_date = service.resume_date(recurring)
            recurring.save()
            if "line_items" in data:
                service.replace_lines(recurring, data["line_items"])

        fresh = self.get_queryset().get(pk=recurring.pk)
        changes = diff(before, service.audit_snapshot(fresh))
        if "line_items" in data:
            after_lines = line_summary(fresh)
            if after_lines != before_lines:
                changes["line_items"] = {"before": before_lines, "after": after_lines}
        if changes:
            action_name = "updated"
            if set(changes) == {"is_active"} or set(changes) == {"is_active", "next_date"}:
                action_name = "resumed" if fresh.is_active else "paused"
            log_action(request, fresh, action_name, changes)
        return Response(service.payload(fresh))

    def destroy(self, request: Request, pk=None) -> Response:
        recurring = self.get_object()
        recurring_id = recurring.pk  # Django clears pk on delete
        snapshot = service.audit_snapshot(recurring)
        recurring.delete()  # lines cascade; generated invoices keep existing (SET_NULL)
        log_action(
            request,
            recurring,
            "deleted",
            snapshot,
            entity_type="recurring_invoice",
            entity_id=recurring_id,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=False, methods=["get"], url_path="pending-invoices")
    def pending_invoices(self, request: Request) -> Response:
        invoices = service.pending_generated_invoices(self.get_workspace())[:PENDING_LIMIT]
        return Response(
            [
                {
                    "id": str(invoice.id),
                    "invoice_number": invoice.invoice_number,
                    "invoice_date": invoice.invoice_date.isoformat()
                    if invoice.invoice_date
                    else None,
                    "direction": invoice.direction,
                    "currency": invoice.currency,
                    "total": paise_to_str(invoice.total_paise),
                    "party": (
                        {"id": str(invoice.party_id), "display_name": invoice.party.display_name}
                        if invoice.party_id
                        else None
                    ),
                    "recurring_invoice_id": (
                        str(invoice.recurring_invoice_id) if invoice.recurring_invoice_id else None
                    ),
                    "frequency": (
                        invoice.recurring_invoice.frequency if invoice.recurring_invoice else None
                    ),
                }
                for invoice in invoices
            ]
        )
