from rest_framework.routers import DefaultRouter

from apps.invoices.views import InvoiceViewSet

router = DefaultRouter()
router.include_root_view = False
router.register("invoices", InvoiceViewSet, basename="invoice")

urlpatterns = router.urls
