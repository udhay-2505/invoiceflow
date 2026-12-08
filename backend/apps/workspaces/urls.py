from django.urls import path

from apps.workspaces import views

urlpatterns = [
    path("audit-log/", views.AuditLogView.as_view(), name="audit-log"),
]
