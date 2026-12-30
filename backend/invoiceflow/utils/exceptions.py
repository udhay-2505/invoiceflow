"""Custom DRF exception handler.

Every error leaves the API in one shape:

    {"error": {"message": str, "code": str, "fields"?: {field: [messages]}}}

Mapping (ARCHITECTURE.md section 11):
    DRF ValidationError            -> 422, with field-level messages
    NotAuthenticated / AuthFailed  -> 401 (DRF would send 403 under SessionAuthentication)
    ObjectDoesNotExist / Http404   -> 404
    WorkspaceScopeError            -> 403 (no active workspace; another workspace's record
                                      is a plain 404, like a missing one)
    Throttled (rate limits)        -> 429, "Too many requests…", Retry-After header
    IntegrityError                 -> 409
    anything unhandled             -> 500, generic message, no traceback
"""

from __future__ import annotations

import logging
from typing import Any

from django.core.exceptions import ObjectDoesNotExist
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import IntegrityError
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)


class WorkspaceScopeError(exceptions.APIException):
    """Raised when a request touches an entity outside the caller's workspace."""

    status_code = status.HTTP_403_FORBIDDEN
    default_detail = "You do not have access to this resource."
    default_code = "workspace_scope"


class StoredFileMissing(exceptions.APIException):
    """A record points at an uploaded file that is no longer in storage (e.g. lost in a
    deploy before uploads were on a persistent volume)."""

    status_code = status.HTTP_404_NOT_FOUND
    default_detail = "This file is no longer available. Please upload it again."
    default_code = "file_missing"


class Conflict(exceptions.APIException):
    """The request is valid but conflicts with the resource's current state."""

    status_code = status.HTTP_409_CONFLICT
    default_detail = "This conflicts with the current state of the resource."
    default_code = "conflict"


def _error(message: str, code: str, http_status: int, fields: dict | None = None) -> Response:
    body: dict[str, Any] = {"message": message, "code": code}
    if fields:
        body["fields"] = fields
    return Response({"error": body}, status=http_status)


def _flatten(detail: Any) -> list[str]:
    """Turn a DRF error detail (str / list / dict, possibly nested) into a flat list of messages."""
    if isinstance(detail, dict):
        return [msg for value in detail.values() for msg in _flatten(value)]
    if isinstance(detail, list):
        return [msg for item in detail for msg in _flatten(item)]
    return [str(detail)]


def _field_errors(detail: Any, prefix: str, out: dict[str, list[str]]) -> None:
    """Flatten nested serializer errors into dotted keys.

    {"custom_values": {"<uuid>": ["Bad"]}}  ->  {"custom_values.<uuid>": ["Bad"]}
    {"items": [{}, {"qty": ["Bad"]}]}       ->  {"items.1.qty": ["Bad"]}
    """
    if isinstance(detail, dict):
        for key, value in detail.items():
            _field_errors(value, f"{prefix}.{key}" if prefix else str(key), out)
    elif isinstance(detail, list) and any(isinstance(item, dict | list) for item in detail):
        for index, item in enumerate(detail):
            _field_errors(item, f"{prefix}.{index}", out)
    else:
        messages = _flatten(detail)
        if messages:
            out[prefix] = messages


def _validation_response(exc: exceptions.ValidationError) -> Response:
    detail = exc.detail
    if isinstance(detail, dict):
        non_field = _flatten(detail.get("non_field_errors", []))
        fields: dict[str, list[str]] = {}
        for key, value in detail.items():
            if key != "non_field_errors":
                _field_errors(value, key, fields)
        message = non_field[0] if non_field else "Validation failed."
        return _error(message, "validation_error", status.HTTP_422_UNPROCESSABLE_ENTITY, fields)
    messages = _flatten(detail)
    message = messages[0] if messages else "Validation failed."
    return _error(message, "validation_error", status.HTTP_422_UNPROCESSABLE_ENTITY)


def custom_exception_handler(exc: Exception, context: dict) -> Response:
    if isinstance(exc, exceptions.ValidationError):
        return _validation_response(exc)

    if isinstance(exc, exceptions.NotAuthenticated | exceptions.AuthenticationFailed):
        return _error(str(exc.detail), exc.get_codes(), status.HTTP_401_UNAUTHORIZED)

    if isinstance(exc, ObjectDoesNotExist | Http404):
        return _error("Not found.", "not_found", status.HTTP_404_NOT_FOUND)

    if isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    if isinstance(exc, IntegrityError):
        logger.warning("Integrity error in %s: %s", _view_name(context), exc)
        return _error(
            "This conflicts with an existing record.", "conflict", status.HTTP_409_CONFLICT
        )

    response = drf_exception_handler(exc, context)
    if response is not None and isinstance(exc, exceptions.APIException):
        code = exc.get_codes()
        code = code if isinstance(code, str) else "error"
        messages = _flatten(exc.detail)
        if type(exc) is exceptions.Throttled:  # subclasses (AI consultant) keep their message
            messages = [_throttled_message(exc.wait)]
        response.data = {"error": {"message": messages[0] if messages else "Error.", "code": code}}
        return response

    logger.exception("Unhandled exception in %s", _view_name(context))
    return _error(
        "Something went wrong. Please try again.",
        "server_error",
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


def _throttled_message(wait: float | None) -> str:
    if not wait:
        return "Too many requests. Please wait a moment and try again."
    minutes = max(1, round(wait / 60))
    if wait < 60:
        return f"Too many requests. Please try again in {int(wait) + 1} seconds."
    return f"Too many requests. Please try again in {minutes} minute{'s' * (minutes != 1)}."


def _view_name(context: dict) -> str:
    view = context.get("view")
    return type(view).__name__ if view is not None else "unknown view"
