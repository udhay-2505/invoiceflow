"""CSV export endpoints (auth required; scoped to the caller's workspace).

GET /api/export/invoices/csv/   same filters as GET /api/invoices/ (no pagination)
GET /api/export/payments/csv/   ?invoice_id=&direction=&party_id=&date_from=&date_to=
                                (dates filter payment_date)
"""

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
from apps.workspaces.mixins import WorkspaceScopeMixin


class InvoiceCsvExportView(WorkspaceScopeMixin, APIView):
    def get(self, request: Request):
        workspace = self.get_workspace()
        # Same filters (and status annotations) as the invoice list; page/page_size ignored.
        qs = filter_invoices(Invoice.objects.all(), request.query_params, workspace)
        filename = f"invoices_{workspace_today(workspace).isoformat()}.csv"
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
        return services.csv_response(
            services.payment_rows(qs, workspace), services.PAYMENT_COLUMNS, filename
        )
