"""Root URL configuration. Every API route lives under /api/."""

from django.urls import include, path

from apps.payments.webhooks import razorpay_webhook
from invoiceflow.views import health

urlpatterns = [
    path("api/health/", health, name="health"),
    # Called by Razorpay directly: signature-verified, CSRF-exempt (Phase 14).
    path("api/webhooks/razorpay/", razorpay_webhook, name="razorpay-webhook"),
    path("api/auth/", include("apps.auth_ext.urls")),
    path("api/", include("apps.parties.urls")),
    path("api/", include("apps.items.urls")),
    path("api/", include("apps.documents.urls")),
    path("api/", include("apps.invoices.urls")),
    path("api/", include("apps.estimates.urls")),
    path("api/", include("apps.payments.urls")),
    path("api/", include("apps.expenses.urls")),
    path("api/", include("apps.dashboard.urls")),
    path("api/", include("apps.export.urls")),
    path("api/", include("apps.reports.urls")),
    path("api/", include("apps.alerts.urls")),
    path("api/", include("apps.goals.urls")),
    path("api/", include("apps.ai_consultant.urls")),
    path("api/", include("apps.workspaces.urls")),
]
