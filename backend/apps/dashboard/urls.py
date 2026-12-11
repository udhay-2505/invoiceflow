from django.urls import path

from apps.dashboard import views

urlpatterns = [
    path("dashboard/", views.KpiView.as_view(), name="dashboard-kpis"),
    path("dashboard/summary/", views.SummaryView.as_view(), name="dashboard-summary"),
    path("dashboard/chart/", views.ChartView.as_view(), name="dashboard-chart"),
]
