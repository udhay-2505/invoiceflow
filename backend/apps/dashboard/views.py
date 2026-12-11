"""Dashboard endpoints (auth required; scoped to the caller's workspace).

GET /api/dashboard/           Phase 17A KPIs + alerts (services/analytics.dashboard_kpis)
GET /api/dashboard/summary/   (pre-17A totals; kept for API compatibility)
GET /api/dashboard/chart/?view=weekly|monthly|yearly&period=0
"""

from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.dashboard import services
from apps.workspaces.mixins import WorkspaceScopeMixin
from invoiceflow.utils.views import EnvelopeMixin
from services import analytics

MAX_PERIOD_OFFSET = 1000


class KpiView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    def get(self, request: Request) -> Response:
        return Response(analytics.dashboard_kpis(self.get_workspace()))


class SummaryView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    def get(self, request: Request) -> Response:
        return Response(services.summary(self.get_workspace()))


class ChartView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    def get(self, request: Request) -> Response:
        view = request.query_params.get("view", "monthly")
        if view not in services.VIEWS:
            raise ValidationError({"view": ["Must be weekly, monthly or yearly."]})
        raw = request.query_params.get("period", "0").strip()
        try:
            period = int(raw)
        except ValueError as exc:
            raise ValidationError({"period": ["Must be a whole number, e.g. 0 or -1."]}) from exc
        if abs(period) > MAX_PERIOD_OFFSET:
            raise ValidationError(
                {"period": [f"Must be between -{MAX_PERIOD_OFFSET} and {MAX_PERIOD_OFFSET}."]}
            )
        try:
            data = services.chart(self.get_workspace(), view, period)
        except (ValueError, OverflowError) as exc:  # e.g. a year outside 1..9999
            raise ValidationError({"period": ["That period is out of range."]}) from exc
        return Response(data)
