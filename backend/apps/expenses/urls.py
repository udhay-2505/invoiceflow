from rest_framework.routers import DefaultRouter

from apps.expenses.views import ExpenseViewSet

router = DefaultRouter()
router.include_root_view = False
router.register("expenses", ExpenseViewSet, basename="expense")

urlpatterns = router.urls
