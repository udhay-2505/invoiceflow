"""Root URL configuration. Every API route lives under /api/."""

from django.urls import include, path

from invoiceflow.views import health

urlpatterns = [
    path("api/health/", health, name="health"),
    path("api/auth/", include("apps.auth_ext.urls")),
    path("api/", include("apps.parties.urls")),
    path("api/", include("apps.items.urls")),
    path("api/", include("apps.documents.urls")),
    path("api/", include("apps.invoices.urls")),
    path("api/", include("apps.estimates.urls")),
    path("api/", include("apps.payments.urls")),
    path("api/", include("apps.dashboard.urls")),
    path("api/", include("apps.export.urls")),
    path("api/", include("apps.workspaces.urls")),
]
