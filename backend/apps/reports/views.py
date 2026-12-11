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
GET  /api/reports/cash-forecast/            90-day forecast (Phase 17B)
POST /api/reports/cash-forecast/scenario/   {delay_days, invoice_ids}: what-if forecast

Money in the JSON is integer paise. Every export is written to the audit log (dataset and
params only, never the file's contents).
"""

import uuid

from rest_framework import serializers, status
from rest_framework.exceptions import APIException, NotFound, ValidationError
from rest_framework.negotiation import DefaultContentNegotiation
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.invoices.models import Invoice
from apps.invoices.services import workspace_today
from apps.reports import exports
from apps.reports.reports import REPORTS
from apps.workspaces.audit import log_action
from apps.workspaces.membership import ALL_ROLES
from apps.workspaces.mixins import WorkspaceScopeMixin
from invoiceflow.utils.exceptions import WorkspaceScopeError
from invoiceflow.utils.views import EnvelopeMixin
from services import cashflow, client_intelligence, health_score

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


# --- Cash flow forecast (Phase 17B) ------------------------------------------------------


class OpeningBalanceRequiredError(APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_detail = "Please set your opening cash balance to enable forecasting."
    default_code = "opening_balance_required"


def _forecast(fn, *args) -> dict:
    try:
        return fn(*args)
    except cashflow.OpeningBalanceRequired:
        raise OpeningBalanceRequiredError() from None


class CashForecastView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    def get(self, request: Request) -> Response:
        return Response(_forecast(cashflow.forecast_90_days, self.get_workspace()))


class ScenarioSerializer(serializers.Serializer):
    delay_days = serializers.IntegerField(min_value=1, max_value=cashflow.MAX_SCENARIO_DELAY_DAYS)
    invoice_ids = serializers.ListField(
        child=serializers.UUIDField(),
        min_length=1,
        max_length=cashflow.MAX_SCENARIO_INVOICES,
    )


class CashForecastScenarioView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    # A what-if calculation: it changes nothing, so every role may run it.
    required_roles = {"POST": ALL_ROLES}

    def post(self, request: Request) -> Response:
        workspace = self.get_workspace()
        serializer = ScenarioSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        ids = set(serializer.validated_data["invoice_ids"])
        found = set(
            Invoice.objects.filter(
                pk__in=ids, workspace=workspace, review_status=Invoice.ReviewStatus.CONFIRMED
            ).values_list("pk", flat=True)
        )
        missing = ids - found
        if missing:
            if Invoice.objects.filter(pk__in=missing).exclude(workspace=workspace).exists():
                raise WorkspaceScopeError()
            raise ValidationError({"invoice_ids": ["One or more invoices weren't found."]})
        data = _forecast(
            cashflow.forecast_scenario, workspace, serializer.validated_data["delay_days"], ids
        )
        return Response(data)


class HealthScoreView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    """Today's business health score, computed live, plus the saved weekly history."""

    def get(self, request: Request) -> Response:
        workspace = self.get_workspace()
        return Response(
            {
                "current": health_score.compute_health_score(workspace),
                "history": health_score.health_history(workspace),
            }
        )


class ClientRankingsView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    def get(self, request: Request) -> Response:
        return Response(client_intelligence.client_rankings(self.get_workspace()))
