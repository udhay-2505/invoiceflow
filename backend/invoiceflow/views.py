"""Project-level views that don't belong to any domain app."""

from django.http import HttpRequest, JsonResponse
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response


@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
def health(request: Request) -> Response:
    """Liveness check. No auth, no database access."""
    return Response({"status": "ok"})


def csrf_failure(request: HttpRequest, reason: str = "") -> JsonResponse:
    """CSRF_FAILURE_VIEW: keep CSRF rejections in the API's standard error shape."""
    return JsonResponse(
        {"error": {"message": "CSRF token missing or invalid.", "code": "csrf_failed"}},
        status=403,
    )
