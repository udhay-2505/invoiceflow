"""Shared DRF view helpers."""

from rest_framework.response import Response


class EnvelopeMixin:
    """Wrap successful response bodies in {"data": ...} (ARCHITECTURE.md section 10).

    Error bodies are already shaped by the exception handler, paginated lists by
    StandardPagination, and empty bodies (204) are left alone.
    """

    def finalize_response(self, request, response, *args, **kwargs):
        if (
            isinstance(response, Response)
            and 200 <= response.status_code < 300
            and response.data is not None
            and not getattr(response, "enveloped", False)
        ):
            response.data = {"data": response.data}
            response.enveloped = True
        return super().finalize_response(request, response, *args, **kwargs)
