"""Root URL configuration. Every API route lives under /api/."""

from django.urls import path

from invoiceflow.views import health

urlpatterns = [
    path("api/health/", health, name="health"),
]
