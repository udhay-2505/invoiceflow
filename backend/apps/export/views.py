"""CSV export endpoints (auth required; scoped to the caller's workspace).

GET /api/export/invoices/csv/   same filters as GET /api/invoices/ (no pagination)
GET /api/export/payments/csv/   ?invoice_id=&direction=&party_id=&date_from=&date_to=
                                (dates filter payment_date)

Each export is written to the audit log (entity_type "export", action "csv_export") with
the filters used and the row count; never the file's contents. The Excel export
(GET /api/invoices/export/) is audited the same way with action "xlsx_export".
"""

import uuid

from rest_framework.request import Request
from rest_framework.views import APIView

from apps.export import services
from apps.invoices.filters import (
    filter_invoices,
    parse_date_range,
    parse_direction,
    parse_uuid_param,
)
from apps.invoices.models import Invoice
from apps.invoices.services import workspace_today
from apps.workspaces.audit import log_action
from apps.workspaces.mixins import WorkspaceScopeMixin


def log_export(request: Request, dataset: str, row_count: int, action: str = "csv_export") -> None:
    """Audit an export. An export isn't a stored record, so each one gets its own id."""
    log_action(
        request,
        None,
        action,
        {
            "dataset": dataset,
            "filters": request.query_params.dict(),
            "row_count": row_count,
        },
        entity_type="export",
        entity_id=uuid.uuid4(),
    )


class InvoiceCsvExportView(WorkspaceScopeMixin, APIView):
    def get(self, request: Request):
        workspace = self.get_workspace()
        # Same filters (and status annotations) as the invoice list; page/page_size ignored.
        qs = filter_invoices(Invoice.objects.all(), request.query_params, workspace)
        filename = f"invoices_{workspace_today(workspace).isoformat()}.csv"
        log_export(request, "invoices", qs.count())
        return services.csv_response(
            services.invoice_rows(qs, workspace), services.INVOICE_COLUMNS, filename
        )


class PaymentCsvExportView(WorkspaceScopeMixin, APIView):
    def get(self, request: Request):
        workspace = self.get_workspace()
        params = request.query_params
        date_from, date_to = parse_date_range(params)
        qs = services.payments_queryset(
            workspace,
            invoice_id=parse_uuid_param(params, "invoice_id"),
            direction=parse_direction(params),
            party_id=parse_uuid_param(params, "party_id"),
            date_from=date_from,
            date_to=date_to,
        )
        filename = f"payments_{workspace_today(workspace).isoformat()}.csv"
        log_export(request, "payments", qs.count())
        return services.csv_response(
            services.payment_rows(qs, workspace), services.PAYMENT_COLUMNS, filename
        )
