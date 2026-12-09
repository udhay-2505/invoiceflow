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

from rest_framework.exceptions import ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.invoices.filters import parse_date_range
from apps.payments.models import Payment
from apps.workspaces.mixins import WorkspaceScopeMixin
from apps.workspaces.models import AuditLog
from invoiceflow.utils.views import EnvelopeMixin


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
