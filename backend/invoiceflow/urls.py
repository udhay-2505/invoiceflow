"""Root URL configuration. Every API route lives under /api/; in production every other
path serves the React app (see the end of this file)."""

from django.urls import include, path, re_path

from apps.payments.webhooks import razorpay_webhook
from invoiceflow.views import FRONTEND_INDEX, health, spa_index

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

# Unknown /api/ paths get a JSON 404 (and other unmatched paths Django's own page).
handler404 = "invoiceflow.views.not_found"

# Production: the React build sits in backend/frontend_dist. WhiteNoise serves its real files
# (/, /assets/…, /favicon.svg) before Django routing; every other path that isn't under /api/
# gets index.html so React Router can render it (deep links, refreshes, email links). Missing
# files under /assets/ and /static/ stay 404s instead of returning HTML. Without a build
# (local development) this route doesn't exist and nothing changes.
if FRONTEND_INDEX.is_file():
    urlpatterns.append(re_path(r"^(?!api/|assets/|static/).*$", spa_index, name="spa"))
