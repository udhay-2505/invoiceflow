from rest_framework.routers import DefaultRouter

from apps.parties.views import CustomFieldDefinitionViewSet, PartyViewSet

router = DefaultRouter()
router.include_root_view = False
router.register("parties", PartyViewSet, basename="party")
router.register("custom-fields", CustomFieldDefinitionViewSet, basename="custom-field")

urlpatterns = router.urls
