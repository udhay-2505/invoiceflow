from rest_framework.routers import DefaultRouter

from apps.items.views import ItemViewSet

router = DefaultRouter()
router.include_root_view = False
router.register("items", ItemViewSet, basename="item")

urlpatterns = router.urls
