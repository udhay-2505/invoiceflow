from django.urls import path
from rest_framework.routers import DefaultRouter

from apps.parties import portal_views
from apps.parties.views import CustomFieldDefinitionViewSet, PartyViewSet

router = DefaultRouter()
router.include_root_view = False
router.register("parties", PartyViewSet, basename="party")
router.register("custom-fields", CustomFieldDefinitionViewSet, basename="custom-field")

urlpatterns = [
    *router.urls,
    # Client portal (Phase 13)
    path(
        "workspace/client-portal/generate/",
        portal_views.ClientPortalGenerateView.as_view(),
        name="client-portal-generate",
    ),
    path(
        "workspace/client-portal/<uuid:party_id>/",
        portal_views.ClientPortalRevokeView.as_view(),
        name="client-portal-revoke",
    ),
    path(
        "client-portal/<str:token>/", portal_views.ClientPortalView.as_view(), name="client-portal"
    ),
    path(
        "client-portal/<str:token>/logo/",
        portal_views.ClientPortalLogoView.as_view(),
        name="client-portal-logo",
    ),
    path(
        "client-portal/<str:token>/invoices/<path:invoice_number>/",
        portal_views.ClientPortalInvoiceView.as_view(),
        name="client-portal-invoice",
    ),
    path("unsubscribe/<str:token>/", portal_views.UnsubscribeView.as_view(), name="unsubscribe"),
]
