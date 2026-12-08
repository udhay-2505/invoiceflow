from django.urls import path

from apps.payments import views

urlpatterns = [
    path(
        "invoices/<uuid:invoice_id>/payments/",
        views.InvoicePaymentsView.as_view(),
        name="invoice-payments",
    ),
    path("payments/", views.RecentPaymentsView.as_view(), name="payments-recent"),
    path("payments/<uuid:pk>/", views.PaymentDetailView.as_view(), name="payment-detail"),
    path(
        "payments/<uuid:pk>/documents/",
        views.PaymentDocumentsView.as_view(),
        name="payment-documents",
    ),
]
