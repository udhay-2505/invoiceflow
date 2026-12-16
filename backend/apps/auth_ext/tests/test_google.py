"""POST /api/auth/google/ — Google ID-token sign-in. Google's verifier is mocked."""

from unittest import mock

import pytest
from google.auth.exceptions import TransportError
from rest_framework.test import APIClient

from apps.auth_ext.models import User
from apps.workspaces.models import WorkspaceMembership, WorkspaceRole

URL = "/api/auth/google/"
CLIENT_ID = "test-client.apps.googleusercontent.com"
VERIFY = "apps.auth_ext.google_views.id_token.verify_oauth2_token"


def _claims(**overrides):
    claims = {
        "iss": "https://accounts.google.com",
        "aud": CLIENT_ID,
        "email": "Priya@Example.com",
        "email_verified": True,
        "name": "Priya Nair",
    }
    claims.update(overrides)
    return claims


@pytest.fixture(autouse=True)
def google_client_id(settings):
    settings.SOCIAL_AUTH_GOOGLE_OAUTH2_KEY = CLIENT_ID


def _post(client, credential="header.payload.signature"):
    return client.post(URL, {"credential": credential}, format="json")


@pytest.mark.django_db
class TestGoogleSignIn:
    def test_new_user_gets_account_workspace_and_session(self, api_client):
        with mock.patch(VERIFY, return_value=_claims()) as verify:
            response = _post(api_client)

        assert response.status_code == 201
        assert verify.call_args.args[2] == CLIENT_ID  # audience is always checked
        body = response.json()["data"]
        assert body["email"] == "priya@example.com"
        user = User.objects.get(email="priya@example.com")
        assert user.name == "Priya Nair"
        assert not user.has_usable_password()
        assert WorkspaceMembership.objects.get(user=user).role == WorkspaceRole.OWNER
        assert api_client.get("/api/auth/me/").status_code == 200

    def test_existing_user_logs_in_without_duplicate(self, api_client, user):
        with mock.patch(VERIFY, return_value=_claims(email=user.email.upper())):
            response = _post(api_client)

        assert response.status_code == 200
        assert response.json()["data"]["email"] == user.email
        assert User.objects.filter(email=user.email).count() == 1
        assert api_client.get("/api/auth/me/").status_code == 200

    def test_invalid_token_is_401(self, api_client):
        with mock.patch(VERIFY, side_effect=ValueError("Wrong recipient")):
            response = _post(api_client)
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "invalid_google_token"
        assert not User.objects.exists()

    def test_unverified_email_is_rejected(self, api_client):
        with mock.patch(VERIFY, return_value=_claims(email_verified=False)):
            response = _post(api_client)
        assert response.status_code == 401
        assert not User.objects.exists()

    def test_inactive_user_is_rejected(self, api_client, user):
        user.is_active = False
        user.save()
        with mock.patch(VERIFY, return_value=_claims(email=user.email)):
            response = _post(api_client)
        assert response.status_code == 401
        assert api_client.get("/api/auth/me/").status_code in (401, 403)

    def test_missing_credential_is_422(self, api_client):
        response = api_client.post(URL, {}, format="json")
        assert response.status_code == 422

    def test_not_configured_is_503_and_never_verifies(self, api_client, settings):
        settings.SOCIAL_AUTH_GOOGLE_OAUTH2_KEY = ""
        with mock.patch(VERIFY) as verify:
            response = _post(api_client)
        assert response.status_code == 503
        verify.assert_not_called()

    def test_google_unreachable_is_503(self, api_client):
        with mock.patch(VERIFY, side_effect=TransportError("timeout")):
            response = _post(api_client)
        assert response.status_code == 503

    def test_csrf_is_required(self, db):
        client = APIClient(enforce_csrf_checks=True)
        with mock.patch(VERIFY, return_value=_claims()):
            response = _post(client)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "csrf_failed"

        client.get("/api/auth/csrf/")
        token = client.cookies["csrftoken"].value
        with mock.patch(VERIFY, return_value=_claims()):
            response = client.post(
                URL, {"credential": "x.y.z"}, format="json", HTTP_X_CSRFTOKEN=token
            )
        assert response.status_code == 201
