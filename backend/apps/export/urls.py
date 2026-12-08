from django.urls import path

from apps.export import views

urlpatterns = [
    path("export/invoices/csv/", views.InvoiceCsvExportView.as_view(), name="export-invoices-csv"),
    path("export/payments/csv/", views.PaymentCsvExportView.as_view(), name="export-payments-csv"),
]
