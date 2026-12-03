"""Health endpoint and the custom exception handler's error shapes."""

import pytest
from django.core.exceptions import ObjectDoesNotExist
from django.db import IntegrityError
from rest_framework import exceptions, serializers
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework.views import APIView

from invoiceflow.utils.exceptions import WorkspaceScopeError, custom_exception_handler


def test_health_needs_no_auth_and_returns_ok():
    response = APIClient().get("/api/health/")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_health_rejects_post():
    response = APIClient().post("/api/health/")
    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


def _handle(exc):
    request = APIRequestFactory().get("/")
    return custom_exception_handler(exc, {"view": APIView(), "request": request})


class TestExceptionHandler:
    def test_field_validation_error_is_422_with_fields(self):
        class S(serializers.Serializer):
            amount = serializers.DecimalField(max_digits=10, decimal_places=2)
            payment_date = serializers.DateField()

        s = S(data={"amount": "abc"})
        assert not s.is_valid()
        response = _handle(exceptions.ValidationError(s.errors))
        assert response.status_code == 422
        error = response.data["error"]
        assert error["code"] == "validation_error"
        assert error["message"] == "Validation failed."
        assert set(error["fields"]) == {"amount", "payment_date"}
        assert all(isinstance(m, str) for msgs in error["fields"].values() for m in msgs)

    def test_non_field_validation_error_uses_its_message(self):
        response = _handle(
            exceptions.ValidationError({"non_field_errors": ["Due date is before invoice date."]})
        )
        assert response.status_code == 422
        assert response.data["error"]["message"] == "Due date is before invoice date."
        assert "fields" not in response.data["error"]

    def test_list_validation_error(self):
        response = _handle(exceptions.ValidationError(["Bad input."]))
        assert response.status_code == 422
        assert response.data["error"]["message"] == "Bad input."

    def test_not_authenticated_is_401(self):
        response = _handle(exceptions.NotAuthenticated())
        assert response.status_code == 401
        assert response.data["error"]["code"] == "not_authenticated"

    def test_object_does_not_exist_is_404(self):
        response = _handle(ObjectDoesNotExist("Invoice matching query does not exist."))
        assert response.status_code == 404
        assert response.data == {"error": {"message": "Not found.", "code": "not_found"}}

    def test_workspace_scope_error_is_403(self):
        response = _handle(WorkspaceScopeError())
        assert response.status_code == 403
        assert response.data["error"]["code"] == "workspace_scope"

    def test_permission_denied_is_403(self):
        response = _handle(exceptions.PermissionDenied())
        assert response.status_code == 403
        assert response.data["error"]["code"] == "permission_denied"

    def test_integrity_error_is_409_without_db_details(self):
        response = _handle(
            IntegrityError('duplicate key value violates unique constraint "secret_idx"')
        )
        assert response.status_code == 409
        assert response.data["error"]["code"] == "conflict"
        assert "secret_idx" not in response.data["error"]["message"]

    def test_unhandled_exception_is_generic_500(self):
        response = _handle(RuntimeError("internal detail /path/to/file.py"))
        assert response.status_code == 500
        assert response.data == {
            "error": {"message": "Something went wrong. Please try again.", "code": "server_error"}
        }


@pytest.mark.parametrize("path", ["/api/health/"])
def test_csrf_middleware_enabled(settings, path):
    assert "django.middleware.csrf.CsrfViewMiddleware" in settings.MIDDLEWARE
