from django.urls import path
from rest_framework.routers import DefaultRouter

from apps.workspaces import views

router = DefaultRouter()
router.include_root_view = False
router.register("workspace/tax-rates", views.TaxRateViewSet, basename="workspace-tax-rate")

urlpatterns = [
    path("audit-log/", views.AuditLogView.as_view(), name="audit-log"),
    path("workspace/settings/", views.WorkspaceSettingsView.as_view(), name="workspace-settings"),
    path("workspace/logo/", views.WorkspaceLogoView.as_view(), name="workspace-logo"),
    path(
        "workspace/logo/serve/", views.WorkspaceLogoServeView.as_view(), name="workspace-logo-serve"
    ),
    *router.urls,
]
