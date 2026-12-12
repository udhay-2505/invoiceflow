"""Project-level views that don't belong to any domain app."""

from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse, JsonResponse
from django.views.decorators.http import require_safe
from django.views.defaults import page_not_found
from rest_framework.decorators import api_view, authentication_classes, permission_classes
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response

# The production React build (copied here by the deploy build step).
FRONTEND_INDEX = settings.BASE_DIR / "frontend_dist" / "index.html"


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


def not_found(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    """handler404: unknown /api/ paths answer in the API's JSON error shape; anything else
    gets Django's default page. Only paths no URL pattern matched reach this."""
    if request.path.startswith("/api/"):
        return JsonResponse({"error": {"message": "Not found.", "code": "not_found"}}, status=404)
    return page_not_found(request, exception or Http404())


@require_safe
def spa_index(request: HttpRequest) -> HttpResponse:
    """The React app's index.html, for every non-API path (React Router takes it from
    there). Only routed when the build exists: see invoiceflow/urls.py."""
    response = HttpResponse(FRONTEND_INDEX.read_bytes(), content_type="text/html; charset=utf-8")
    # Each deploy ships a new index.html pointing at new hashed assets: never cache it.
    response["Cache-Control"] = "no-cache"
    return response
