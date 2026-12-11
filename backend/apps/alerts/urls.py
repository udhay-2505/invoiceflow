from django.urls import path

from apps.alerts import views

urlpatterns = [
    path("alerts/", views.AlertListView.as_view(), name="alert-list"),
    path("alerts/dismiss-all/", views.AlertDismissAllView.as_view(), name="alert-dismiss-all"),
    path("alerts/generate/", views.AlertGenerateView.as_view(), name="alert-generate"),
    path("alerts/<uuid:pk>/dismiss/", views.AlertDismissView.as_view(), name="alert-dismiss"),
]
