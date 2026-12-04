from django.urls import path
from django.views.decorators.clickjacking import xframe_options_sameorigin

from apps.documents import views

urlpatterns = [
    path("documents/upload/", views.DocumentUploadView.as_view(), name="document-upload"),
    # Same-origin framing so the app can preview PDFs in an iframe; DENY elsewhere.
    path(
        "documents/<uuid:pk>/file/",
        xframe_options_sameorigin(views.DocumentFileView.as_view()),
        name="document-file",
    ),
    path("documents/<uuid:pk>/", views.DocumentDetailView.as_view(), name="document-detail"),
]
