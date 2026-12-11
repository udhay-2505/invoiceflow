"""Financial report endpoints (Phase 17A). Auth required; any workspace role may read.

GET /api/reports/pl/                    ?date_from&date_to   (default: current fiscal year)
GET /api/reports/receivables-aging/     ?as_of               (default: today)
GET /api/reports/payables-aging/        ?as_of
GET /api/reports/gst-summary/           ?date_from&date_to   (default: current GST quarter)
GET /api/reports/cash-flow/             ?date_from&date_to   (default: last 6 months)
GET /api/reports/party-statement/       ?party_id (required)&date_from&date_to
GET /api/reports/estimate-conversion/   ?date_from&date_to   (default: current fiscal year)
GET /api/reports/revenue-trend/         ?months (default 12, max 24)
GET /api/reports/{report}/export/       ?format=csv|pdf plus the report's own params

Money in the JSON is integer paise. Every export is written to the audit log (dataset and
params only, never the file's contents).
"""

import uuid

from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.invoices.services import workspace_today
from apps.reports import exports
from apps.reports.reports import REPORTS
from apps.workspaces.audit import log_action
from apps.workspaces.mixins import WorkspaceScopeMixin
from invoiceflow.utils.views import EnvelopeMixin

EXPORT_FORMATS = ("csv", "pdf")


class ReportView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    report_slug: str = ""

    def get(self, request: Request) -> Response:
        return Response(REPORTS[self.report_slug].data(self.get_workspace(), request.query_params))


class IgnoreFormatParamNegotiation(DefaultContentNegotiation):
    """`?format=csv|pdf` picks the export file type here. DRF would otherwise read it as a
    renderer override and answer 404 (there's no "csv" renderer); errors stay JSON."""

    def select_renderer(self, request, renderers, format_suffix=None):
        return renderers[0], renderers[0].media_type


class ReportExportView(WorkspaceScopeMixin, APIView):
    content_negotiation_class = IgnoreFormatParamNegotiation

    def get(self, request: Request, report: str):
        definition = REPORTS.get(report)
        if definition is None:
            raise NotFound("Unknown report.")
        file_format = request.query_params.get("format", "").strip().lower()
        if file_format not in EXPORT_FORMATS:
            raise ValidationError({"format": ["Must be csv or pdf."]})
        workspace = self.get_workspace()
        data = definition.data(workspace, request.query_params)
        document = definition.document(data)
        filename = definition.filename(data, file_format)
        log_action(
            request,
            None,
            "report_export",
            {"report": report, "format": file_format, "params": request.query_params.dict()},
            entity_type="export",
            entity_id=uuid.uuid4(),
        )
        if file_format == "csv":
            return exports.csv_response(document, workspace, filename)
        return exports.pdf_response(document, workspace, filename, workspace_today(workspace))
