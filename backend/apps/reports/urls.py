from django.urls import path

from apps.reports import views
from apps.reports.reports import REPORTS

urlpatterns = [
    path(
        f"reports/{slug}/",
        views.ReportView.as_view(report_slug=slug),
        name=f"report-{slug}",
    )
    for slug in REPORTS
] + [
    path("reports/cash-forecast/", views.CashForecastView.as_view(), name="report-cash-forecast"),
    path(
        "reports/cash-forecast/scenario/",
        views.CashForecastScenarioView.as_view(),
        name="report-cash-forecast-scenario",
    ),
    path(
        "reports/<slug:report>/export/",
        views.ReportExportView.as_view(),
        name="report-export",
    ),
]
