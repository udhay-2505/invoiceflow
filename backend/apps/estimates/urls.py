from django.urls import path
from rest_framework.routers import DefaultRouter

from apps.estimates.views import (
    EstimatePortalLogoView,
    EstimatePortalRespondView,
    EstimatePortalView,
    EstimateViewSet,
)

router = DefaultRouter()
router.include_root_view = False
router.register("estimates", EstimateViewSet, basename="estimate")

urlpatterns = [
    *router.urls,
    path("estimate-portal/<str:token>/", EstimatePortalView.as_view(), name="estimate-portal"),
    path(
        "estimate-portal/<str:token>/logo/",
        EstimatePortalLogoView.as_view(),
        name="estimate-portal-logo",
    ),
    path(
        "estimate-portal/<str:token>/respond/",
        EstimatePortalRespondView.as_view(),
        name="estimate-portal-respond",
    ),
]
