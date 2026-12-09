"""Auth endpoints: register/login/me/logout flow, password change and reset, CSRF, 401s."""

import logging
import re
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.auth_ext.models import PasswordResetToken, User
from apps.auth_ext.services import hash_token
from apps.parties.models import CustomFieldDefinition
from conftest import DEFAULT_PASSWORD

pytestmark = pytest.mark.django_db

REGISTER_PAYLOAD = {
    "name": "Asha Rao",
    "email": "Asha@Example.com",
    "password": DEFAULT_PASSWORD,
    "workspace_name": "Acme Traders",
}


def _register(client: APIClient, **overrides):
    return client.post("/api/auth/register/", {**REGISTER_PAYLOAD, **overrides}, format="json")


class TestFullFlow:
    def test_register_login_me_logout(self, api_client):
        # Register: creates the workspace and logs the new user in.
        response = _register(api_client)
        assert response.status_code == 201
        body = response.json()["data"]
        assert body["email"] == "asha@example.com"
        assert body["name"] == "Asha Rao"
        assert body["role"] == "owner"
        assert body["workspace"]["name"] == "Acme Traders"
        assert body["workspace"]["timezone"] == "Asia/Kolkata"
        assert body["workspace"]["reminder_window_days"] == 7
        assert body["workspace"]["default_currency"] == "INR"
        assert "password" not in body
        assert api_client.get("/api/auth/me/").status_code == 200

        # Logout ends the session.
        assert api_client.post("/api/auth/logout/").status_code == 204
        assert api_client.get("/api/auth/me/").status_code == 401

        # Log back in (email is case-insensitive).
        response = api_client.post(
            "/api/auth/login/",
            {"email": "ASHA@example.com", "password": DEFAULT_PASSWORD},
            format="json",
        )
        assert response.status_code == 200
        assert response.json()["data"]["email"] == "asha@example.com"
        assert "password" not in response.json()["data"]

        me = api_client.get("/api/auth/me/")
        assert me.status_code == 200
        assert me.json()["data"]["workspace"]["id"] == body["workspace"]["id"]

        assert api_client.post("/api/auth/logout/").status_code == 204
        assert api_client.get("/api/auth/me/").status_code == 401


class TestRegister:
    def test_ids_are_uuids(self, api_client):
        body = _register(api_client).json()["data"]
        uuid_re = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
        assert uuid_re.match(body["id"])
        assert uuid_re.match(body["workspace"]["id"])

    def test_password_is_hashed(self, api_client):
        _register(api_client)
        user = User.objects.get(email="asha@example.com")
        assert user.password != DEFAULT_PASSWORD
        assert user.check_password(DEFAULT_PASSWORD)

    def test_seeds_default_custom_fields(self, api_client):
        workspace_id = _register(api_client).json()["data"]["workspace"]["id"]
        fields = list(CustomFieldDefinition.objects.filter(workspace_id=workspace_id))
        assert [f.label for f in fields] == ["PAN Number", "Credit Limit", "Payment Terms"]
        assert [f.field_type for f in fields] == ["text", "number", "dropdown"]
        assert fields[0].dropdown_options is None
        assert fields[2].dropdown_options  # non-empty list for dropdown

    def test_duplicate_email_rejected_case_insensitively(self, api_client):
        _register(api_client)
        response = _register(APIClient(), email="asha@EXAMPLE.com")
        assert response.status_code == 422
        assert "email" in response.json()["error"]["fields"]

    def test_weak_password_rejected(self, api_client):
        response = _register(api_client, password="12345")
        assert response.status_code == 422
        assert "password" in response.json()["error"]["fields"]
        assert not User.objects.exists()

    def test_missing_fields_rejected(self, api_client):
        response = api_client.post("/api/auth/register/", {}, format="json")
        assert response.status_code == 422
        assert set(response.json()["error"]["fields"]) == {
            "name",
            "email",
            "password",
            "workspace_name",
        }


class TestLogin:
    def test_wrong_password_is_401(self, api_client, user):
        response = api_client.post(
            "/api/auth/login/", {"email": user.email, "password": "wrong-pass"}, format="json"
        )
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "invalid_credentials"

    def test_unknown_email_gets_same_error(self, api_client, db):
        response = api_client.post(
            "/api/auth/login/",
            {"email": "nobody@example.com", "password": DEFAULT_PASSWORD},
            format="json",
        )
        assert response.status_code == 401
        assert response.json()["error"]["message"] == "Invalid email or password."

    def test_inactive_user_cannot_log_in(self, api_client, user):
        user.is_active = False
        user.save()
        response = api_client.post(
            "/api/auth/login/", {"email": user.email, "password": DEFAULT_PASSWORD}, format="json"
        )
        assert response.status_code == 401


class TestUnauthenticated:
    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("get", "/api/auth/me/"),
            ("put", "/api/auth/me/"),
            ("post", "/api/auth/logout/"),
            ("post", "/api/auth/password/change/"),
        ],
    )
    def test_protected_endpoints_reject_anonymous(self, api_client, method, path):
        response = getattr(api_client, method)(path, {}, format="json")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "not_authenticated"


class TestMe:
    def test_update_name_timezone_and_reminder_window(self, auth_client, user):
        response = auth_client.put(
            "/api/auth/me/",
            {"name": "Asha R.", "timezone": "Asia/Dubai", "reminder_window_days": 10},
            format="json",
        )
        assert response.status_code == 200
        body = response.json()["data"]
        assert body["name"] == "Asha R."
        assert body["workspace"]["timezone"] == "Asia/Dubai"
        assert body["workspace"]["reminder_window_days"] == 10

        user.refresh_from_db()
        assert user.name == "Asha R."
        assert user.profile.workspace.timezone == "Asia/Dubai"

    def test_rejects_unknown_timezone(self, auth_client):
        response = auth_client.put("/api/auth/me/", {"timezone": "Mars/Olympus"}, format="json")
        assert response.status_code == 422
        assert "timezone" in response.json()["error"]["fields"]

    @pytest.mark.parametrize("days", [0, -3])
    def test_rejects_non_positive_reminder_window(self, auth_client, days):
        response = auth_client.put("/api/auth/me/", {"reminder_window_days": days}, format="json")
        assert response.status_code == 422


class TestPasswordChange:
    URL = "/api/auth/password/change/"
    NEW = "An0ther-Secret!"

    def test_change_password(self, auth_client, user):
        response = auth_client.post(
            self.URL, {"old_password": DEFAULT_PASSWORD, "new_password": self.NEW}, format="json"
        )
        assert response.status_code == 204
        # The session that changed the password stays logged in.
        assert auth_client.get("/api/auth/me/").status_code == 200

        fresh = APIClient()
        old = fresh.post(
            "/api/auth/login/", {"email": user.email, "password": DEFAULT_PASSWORD}, format="json"
        )
        assert old.status_code == 401
        new = fresh.post(
            "/api/auth/login/", {"email": user.email, "password": self.NEW}, format="json"
        )
        assert new.status_code == 200

    def test_other_sessions_are_logged_out(self, auth_client, user):
        other = APIClient()
        other.force_login(user)
        auth_client.post(
            self.URL, {"old_password": DEFAULT_PASSWORD, "new_password": self.NEW}, format="json"
        )
        assert other.get("/api/auth/me/").status_code == 401

    def test_wrong_old_password(self, auth_client, user):
        response = auth_client.post(
            self.URL, {"old_password": "nope", "new_password": self.NEW}, format="json"
        )
        assert response.status_code == 422
        assert "old_password" in response.json()["error"]["fields"]
        user.refresh_from_db()
        assert user.check_password(DEFAULT_PASSWORD)

    def test_weak_new_password(self, auth_client):
        response = auth_client.post(
            self.URL, {"old_password": DEFAULT_PASSWORD, "new_password": "short"}, format="json"
        )
        assert response.status_code == 422
        assert "new_password" in response.json()["error"]["fields"]


class TestPasswordReset:
    REQUEST_URL = "/api/auth/password/reset/request/"
    CONFIRM_URL = "/api/auth/password/reset/confirm/"
    NEW = "Fresh-Passw0rd!"

    def _request_token(self, client, email, caplog) -> str:
        from django.core import mail

        mail.outbox.clear()
        response = client.post(self.REQUEST_URL, {"email": email}, format="json")
        assert response.status_code == 202
        assert len(mail.outbox) == 1, "the reset link should be emailed"
        match = re.search(r"reset-password\?token=([A-Za-z0-9_-]+)", mail.outbox[0].body)
        assert match
        return match.group(1)

    def test_full_reset_flow(self, api_client, user, caplog):
        token = self._request_token(api_client, user.email, caplog)

        # Only the hash is stored.
        record = PasswordResetToken.objects.get(user=user)
        assert record.token_hash == hash_token(token)
        assert record.token_hash != token

        response = api_client.post(
            self.CONFIRM_URL, {"token": token, "new_password": self.NEW}, format="json"
        )
        assert response.status_code == 204
        user.refresh_from_db()
        assert user.check_password(self.NEW)
        assert not PasswordResetToken.objects.filter(user=user).exists()

        # A token works once.
        again = api_client.post(
            self.CONFIRM_URL, {"token": token, "new_password": "Yet-An0ther!"}, format="json"
        )
        assert again.status_code == 422
        assert "token" in again.json()["error"]["fields"]

    def test_unknown_email_gives_same_response_and_no_token(self, api_client, db, caplog):
        with caplog.at_level(logging.INFO, logger="apps.auth_ext.services"):
            response = api_client.post(
                self.REQUEST_URL, {"email": "ghost@example.com"}, format="json"
            )
        assert response.status_code == 202
        assert not PasswordResetToken.objects.exists()
        assert "reset-password" not in caplog.text

    def test_expired_token_rejected(self, api_client, user, caplog):
        token = self._request_token(api_client, user.email, caplog)
        PasswordResetToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        response = api_client.post(
            self.CONFIRM_URL, {"token": token, "new_password": self.NEW}, format="json"
        )
        assert response.status_code == 422
        user.refresh_from_db()
        assert user.check_password(DEFAULT_PASSWORD)

    def test_new_request_invalidates_previous_token(self, api_client, user, caplog):
        first = self._request_token(api_client, user.email, caplog)
        second = self._request_token(api_client, user.email, caplog)
        assert first != second
        stale = api_client.post(
            self.CONFIRM_URL, {"token": first, "new_password": self.NEW}, format="json"
        )
        assert stale.status_code == 422
        ok = api_client.post(
            self.CONFIRM_URL, {"token": second, "new_password": self.NEW}, format="json"
        )
        assert ok.status_code == 204

    def test_garbage_token_rejected(self, api_client, db):
        response = api_client.post(
            self.CONFIRM_URL, {"token": "not-a-token", "new_password": self.NEW}, format="json"
        )
        assert response.status_code == 422


class TestCsrf:
    def test_csrf_endpoint_sets_cookie_and_returns_token(self, api_client, db):
        response = api_client.get("/api/auth/csrf/")
        assert response.status_code == 200
        assert response.json()["csrfToken"]
        assert "csrftoken" in response.cookies

    def test_login_without_csrf_token_is_rejected(self, user):
        client = APIClient(enforce_csrf_checks=True)
        response = client.post(
            "/api/auth/login/", {"email": user.email, "password": DEFAULT_PASSWORD}, format="json"
        )
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "csrf_failed"

    def test_login_with_csrf_token_succeeds(self, user):
        client = APIClient(enforce_csrf_checks=True)
        client.get("/api/auth/csrf/")
        token = client.cookies["csrftoken"].value
        response = client.post(
            "/api/auth/login/",
            {"email": user.email, "password": DEFAULT_PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        assert response.status_code == 200

    def test_authenticated_post_without_csrf_token_is_rejected(self, user):
        client = APIClient(enforce_csrf_checks=True)
        client.force_login(user)
        response = client.post("/api/auth/logout/")
        assert response.status_code == 403
