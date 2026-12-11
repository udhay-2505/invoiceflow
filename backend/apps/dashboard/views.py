"""Dashboard endpoints (auth required; scoped to the caller's workspace).

GET /api/dashboard/?period=weekly|monthly|yearly|fiscal_year
                              Phase 17A KPIs + 17D alerts (top 3) and goal progress; the
                              period_* KPIs follow `period` (unknown or missing: monthly)
GET /api/dashboard/summary/   (pre-17A totals; kept for API compatibility)
GET /api/dashboard/chart/?view=weekly|monthly|yearly&period=0
"""

from rest_framework.exceptions import ValidationError
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.alerts.serializers import BusinessAlertSerializer
from apps.dashboard import services
from apps.workspaces.mixins import WorkspaceScopeMixin
from invoiceflow.utils.views import EnvelopeMixin
from services import alert_engine, analytics, goals

MAX_PERIOD_OFFSET = 1000


DASHBOARD_ALERTS = 3


class KpiView(EnvelopeMixin, WorkspaceScopeMixin, APIView):
    """KPIs plus the top 3 active alerts (critical first) and every active goal's progress.
    Alerts are generated here at most once a day per workspace (alert_engine.generate_if_due)
    so they exist even before the daily job is scheduled."""

    def get(self, request: Request) -> Response:
        workspace = self.get_workspace()
        alert_engine.generate_if_due(workspace)
        alerts = alert_engine.active_alerts(workspace)[:DASHBOARD_ALERTS]
        return Response(
            {
                **analytics.dashboard_kpis(workspace, request.query_params.get("period")),
                "alerts": BusinessAlertSerializer(alerts, many=True).data,
                "goals": goals.compute_all_goals(workspace),
            }
        )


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
