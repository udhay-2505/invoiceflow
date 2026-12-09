from django.urls import path
from rest_framework.routers import DefaultRouter

from apps.invoices.portal_views import (
    InvoicePortalLogoView,
    InvoicePortalPdfView,
    InvoicePortalView,
)
from apps.invoices.views import InvoiceViewSet

router = DefaultRouter()
router.include_root_view = False
router.register("invoices", InvoiceViewSet, basename="invoice")

urlpatterns = [
    *router.urls,
    path("invoice-portal/<str:token>/", InvoicePortalView.as_view(), name="invoice-portal"),
    path(
        "invoice-portal/<str:token>/logo/",
        InvoicePortalLogoView.as_view(),
        name="invoice-portal-logo",
    ),
    path(
        "invoice-portal/<str:token>/pdf/", InvoicePortalPdfView.as_view(), name="invoice-portal-pdf"
    ),
]
