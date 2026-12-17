from django.urls import path
from rest_framework.routers import DefaultRouter

from apps.invoices.portal_views import (
    InvoicePortalLogoView,
    InvoicePortalPaymentCallbackView,
    InvoicePortalPdfView,
    InvoicePortalRazorpayOrderView,
    InvoicePortalView,
)
from apps.invoices.recurring_views import RecurringInvoiceViewSet
from apps.invoices.views import InvoiceViewSet

router = DefaultRouter()
router.include_root_view = False
router.register("invoices", InvoiceViewSet, basename="invoice")
router.register("recurring-invoices", RecurringInvoiceViewSet, basename="recurring-invoice")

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
    path(
        "invoice-portal/<str:token>/razorpay-order/",
        InvoicePortalRazorpayOrderView.as_view(),
        name="invoice-portal-razorpay-order",
    ),
    path(
        "invoice-portal/<str:token>/payment-callback/",
        InvoicePortalPaymentCallbackView.as_view(),
        name="invoice-portal-payment-callback",
    ),
]
