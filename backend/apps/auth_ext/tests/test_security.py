"""Security audit fixes: rate limiting (#2), client IP (#10), email verification and
account claiming (#1), security headers (#7, #11)."""

import re
from unittest import mock

import pytest
from django.core import mail
from django.core.signing import TimestampSigner
from rest_framework.test import APIClient

from apps.auth_ext import verification
from apps.auth_ext.models import User
from apps.parties.models import Party
from apps.workspaces.models import AuditLog
from conftest import DEFAULT_PASSWORD
from invoiceflow.utils.throttling import client_ip

pytestmark = pytest.mark.django_db

LOGIN = "/api/auth/login/"
REGISTER = "/api/auth/register/"
RESET = "/api/auth/password/reset/request/"
RESET_CONFIRM = "/api/auth/password/reset/confirm/"
VERIFY = "/api/auth/verify-email/"
RESEND = "/api/auth/verify-email/resend/"
GOOGLE = "/api/auth/google/"
GOOGLE_VERIFY = "apps.auth_ext.google_views.id_token.verify_oauth2_token"
INVITE = "/api/workspaces/invitations/"


def login(client, email, password=DEFAULT_PASSWORD, **extra):
    return client.post(LOGIN, {"email": email, "password": password}, format="json", **extra)


@pytest.fixture
def limits(settings):
    """Small limits, so a test can reach them."""

    def _set(**rates):
        settings.RATE_LIMITS = {**settings.RATE_LIMITS, **rates}

    return _set


class TestRateLimits:
    def test_login_is_limited_per_ip(self, api_client, user, limits):
        limits(login="3/m")
        for _ in range(3):
            assert login(api_client, "nobody@example.com", "x").status_code == 401
        response = login(api_client, user.email)  # even the right password: per IP
        assert response.status_code == 429
        assert response.json()["error"]["code"] == "throttled"
        assert response.json()["error"]["message"].startswith("Too many requests.")
        assert int(response["Retry-After"]) > 0

    def test_wrong_passwords_lock_the_account_not_the_ip(self, user, limits):
        limits(login_failures="3/h")
        for n in range(3):
            client = APIClient(REMOTE_ADDR=f"10.0.0.{n}")  # spread over many IPs
            assert login(client, user.email, "wrong").status_code == 401
        blocked = login(APIClient(REMOTE_ADDR="10.0.0.9"), user.email)
        assert blocked.status_code == 429
        # Other accounts aren't affected.
        assert login(APIClient(REMOTE_ADDR="10.0.0.9"), "other@example.com", "x").status_code == 401

    def test_a_successful_login_clears_the_failures(self, api_client, user, limits):
        limits(login_failures="3/h")
        for _ in range(2):
            login(api_client, user.email, "wrong")
        assert login(api_client, user.email).status_code == 200
        for _ in range(2):
            assert login(APIClient(), user.email, "wrong").status_code == 401
        assert login(APIClient(), user.email).status_code == 200

    def test_password_reset_is_limited_per_email(self, user, limits):
        limits(password_reset_email="2/h")
        mail.outbox.clear()
        for n in range(2):
            client = APIClient(REMOTE_ADDR=f"10.1.0.{n}")
            assert client.post(RESET, {"email": user.email}, format="json").status_code == 202
        client = APIClient(REMOTE_ADDR="10.1.0.9")
        response = client.post(RESET, {"email": user.email.upper()}, format="json")
        assert response.status_code == 429
        assert len(mail.outbox) == 2  # no third email

    def test_register_is_limited_per_ip(self, limits):
        limits(register="2/h")
        statuses = [
            APIClient(REMOTE_ADDR="10.2.0.1")
            .post(  # a new visitor each time, same IP
                REGISTER,
                {
                    "name": "A",
                    "email": f"new{n}@example.com",
                    "password": "Str0ng-Passw0rd!",
                    "workspace_name": "W",
                },
                format="json",
            )
            .status_code
            for n in range(3)
        ]
        assert statuses[2] == 429

    def test_public_portal_is_limited(self, api_client, limits):
        limits(portal="2/m")
        statuses = [api_client.get("/api/invoice-portal/bad-token/").status_code for _ in range(3)]
        assert statuses == [410, 410, 429]

    def test_logged_in_limits_are_per_user(self, auth_client, other_client, limits):
        limits(password_change="1/h")
        body = {"current_password": "wrong", "new_password": "Another-Passw0rd!"}
        auth_client.post("/api/auth/password/change/", body, format="json")
        assert (
            auth_client.post("/api/auth/password/change/", body, format="json").status_code == 429
        )
        assert (
            other_client.post("/api/auth/password/change/", body, format="json").status_code != 429
        )


class TestClientIp:
    def test_remote_addr_by_default(self, rf):
        request = rf.get("/", REMOTE_ADDR="1.2.3.4", HTTP_X_FORWARDED_FOR="6.6.6.6")
        assert client_ip(request) == "1.2.3.4"  # X-Forwarded-For is never trusted

    def test_configured_proxy_header(self, rf, settings):
        settings.CLIENT_IP_HEADER = "HTTP_X_REAL_IP"
        request = rf.get("/", REMOTE_ADDR="10.0.0.1", HTTP_X_REAL_IP="203.0.113.7")
        assert client_ip(request) == "203.0.113.7"
        assert client_ip(rf.get("/", REMOTE_ADDR="10.0.0.1")) == "10.0.0.1"  # header missing

    def test_limits_follow_the_proxy_header(self, settings, limits, user):
        settings.CLIENT_IP_HEADER = "HTTP_X_REAL_IP"
        limits(login="1/m")
        proxy = APIClient(REMOTE_ADDR="10.0.0.1")  # every request arrives from the proxy
        assert login(proxy, "a@example.com", "x", HTTP_X_REAL_IP="203.0.113.1").status_code == 401
        assert login(proxy, "a@example.com", "x", HTTP_X_REAL_IP="203.0.113.2").status_code == 401
        assert login(proxy, "a@example.com", "x", HTTP_X_REAL_IP="203.0.113.1").status_code == 429

    def test_login_audit_records_the_client_ip(self, settings, user):
        settings.CLIENT_IP_HEADER = "HTTP_X_REAL_IP"
        client = APIClient(REMOTE_ADDR="10.0.0.1")
        assert login(client, user.email, HTTP_X_REAL_IP="203.0.113.9").status_code == 200
        assert AuditLog.objects.get(action="login").changes["ip"] == "203.0.113.9"


def verification_token_from_outbox() -> str:
    match = re.search(r"verify-email\?token=([^\s\"<]+)", mail.outbox[-1].body)
    assert match, "the verification link should be emailed"
    return match.group(1)


class TestEmailVerification:
    def register(self, client, email="new.owner+books@example.com"):
        mail.outbox.clear()
        response = client.post(
            REGISTER,
            {
                "name": "New Owner",
                "email": email,
                "password": "Str0ng-Passw0rd!",
                "workspace_name": "New Co",
            },
            format="json",
        )
        assert response.status_code == 201, response.json()
        return response

    def test_registration_is_unverified_and_emails_a_link(self, api_client):
        response = self.register(api_client)
        assert response.json()["data"]["email_verified"] is False
        assert mail.outbox[-1].to == ["new.owner+books@example.com"]
        assert "Verify" in mail.outbox[-1].subject

    def test_the_link_verifies(self, api_client):
        self.register(api_client)
        token = verification_token_from_outbox()
        response = APIClient().post(VERIFY, {"token": token}, format="json")
        assert response.status_code == 200
        assert User.objects.get(email="new.owner+books@example.com").email_verified is True
        assert AuditLog.objects.filter(action="email_verified").exists()
        assert api_client.get("/api/auth/me/").json()["data"]["email_verified"] is True

    @pytest.mark.parametrize("token", ["", "garbage", "a:b:c"])
    def test_bad_tokens(self, api_client, token):
        response = api_client.post(VERIFY, {"token": token}, format="json")
        assert response.status_code == 422
        assert "token" in response.json()["error"]["fields"]

    def test_expired_token(self, api_client):
        self.register(api_client)
        token = verification_token_from_outbox()
        with mock.patch("apps.auth_ext.verification.MAX_AGE", new=-1):
            assert api_client.post(VERIFY, {"token": token}, format="json").status_code == 422

    def test_a_changed_email_invalidates_the_link(self, api_client):
        self.register(api_client)
        token = verification_token_from_outbox()
        User.objects.filter(email="new.owner+books@example.com").update(email="x@example.com")
        assert api_client.post(VERIFY, {"token": token}, format="json").status_code == 422

    def test_a_token_from_another_signer_is_rejected(self, api_client, user):
        forged = TimestampSigner(salt="something-else").sign(str(user.pk))
        assert api_client.post(VERIFY, {"token": forged}, format="json").status_code == 422

    def test_resend(self, api_client):
        self.register(api_client)
        mail.outbox.clear()
        response = api_client.post(RESEND)
        assert response.status_code == 202 and response.json()["data"]["sent"] is True
        assert len(mail.outbox) == 1

    def test_resend_when_verified(self, auth_client):
        response = auth_client.post(RESEND)
        assert response.status_code == 200
        assert response.json()["data"] == {"email_verified": True, "sent": False}

    def test_unverified_owner_cannot_invite(self, make_user):
        owner = make_user(email="fresh@example.com", email_verified=False)
        client = APIClient()
        client.force_login(owner)
        response = client.post(
            INVITE, {"email": "friend@example.com", "role": "admin"}, format="json"
        )
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "email_unverified"


@pytest.fixture
def squatter(make_user):
    """Someone registered the victim's email with their own password (never verified),
    and shared a client-portal link from that workspace."""
    user = make_user(
        email="victim@example.com", password="Squatter-Passw0rd!", email_verified=False
    )
    party = Party.objects.create(
        workspace=user.profile.workspace, type="customer", display_name="C", portal_token="tok"
    )
    return user, party


class TestAccountClaiming:
    def google(self, client, email="victim@example.com"):
        claims = {"email": email, "email_verified": True, "name": "Victim"}
        with mock.patch(GOOGLE_VERIFY, return_value=claims):
            return client.post(GOOGLE, {"credential": "a.b.c"}, format="json")

    @pytest.fixture(autouse=True)
    def google_client_id(self, settings):
        settings.SOCIAL_AUTH_GOOGLE_OAUTH2_KEY = "test-client"

    def test_google_claims_an_unverified_account(self, squatter):
        user, party = squatter
        squatter_session = APIClient()
        assert login(squatter_session, user.email, "Squatter-Passw0rd!").status_code == 200

        assert self.google(APIClient()).status_code == 200
        user.refresh_from_db()
        party.refresh_from_db()
        assert user.email_verified is True
        assert not user.has_usable_password()  # the squatter's password is gone
        assert party.portal_token == ""  # their shared portal link is dead
        assert AuditLog.objects.filter(action="account_claimed").exists()
        # The squatter's existing session ends, and the password no longer works.
        assert squatter_session.get("/api/auth/me/").status_code == 401
        assert login(APIClient(), user.email, "Squatter-Passw0rd!").status_code == 401

    def test_google_leaves_a_verified_account_alone(self, user):
        party = Party.objects.create(
            workspace=user.profile.workspace, type="customer", display_name="C", portal_token="t"
        )
        assert self.google(APIClient(), email=user.email).status_code == 200
        user.refresh_from_db()
        party.refresh_from_db()
        assert user.has_usable_password() and party.portal_token == "t"
        assert not AuditLog.objects.filter(action="account_claimed").exists()

    def test_new_google_users_are_verified(self):
        response = self.google(APIClient(), email="brand.new@example.com")
        assert response.status_code == 201
        assert response.json()["data"]["email_verified"] is True

    def test_password_reset_claims_an_unverified_account(self, squatter):
        user, party = squatter
        mail.outbox.clear()
        APIClient().post(RESET, {"email": user.email}, format="json")
        token = re.search(r"reset-password\?token=([A-Za-z0-9_-]+)", mail.outbox[0].body).group(1)
        response = APIClient().post(
            RESET_CONFIRM, {"token": token, "new_password": "Owner-Passw0rd!"}, format="json"
        )
        assert response.status_code == 204
        user.refresh_from_db()
        party.refresh_from_db()
        assert user.email_verified is True and party.portal_token == ""
        assert login(APIClient(), user.email, "Owner-Passw0rd!").status_code == 200

    def test_claim_is_a_no_op_once_verified(self, user):
        assert verification.claim_account(user, drop_password=True) is False
        user.refresh_from_db()
        assert user.has_usable_password()


class TestSecurityHeaders:
    def test_api_responses_have_csp_and_deny_framing(self, api_client):
        response = api_client.get("/api/health/")
        csp = response["Content-Security-Policy"]
        assert "frame-ancestors 'none'" in csp
        assert "default-src 'self'" in csp and "object-src 'none'" in csp
        assert "https://checkout.razorpay.com" in csp
        assert "https://accounts.google.com/gsi/client" in csp
        assert response["X-Frame-Options"] == "DENY"

    def test_same_origin_frames_keep_working(self, auth_client, upload):
        document_id = upload("pdf").json()["data"]["document_id"]
        response = auth_client.get(f"/api/documents/{document_id}/file/")
        assert response["X-Frame-Options"] == "SAMEORIGIN"
        assert "frame-ancestors 'self'" in response["Content-Security-Policy"]

    def test_whitenoise_files_get_the_headers(self):
        from invoiceflow.utils.security_headers import whitenoise_headers

        headers = {}
        whitenoise_headers(headers, "/app/frontend_dist/index.html", "/")
        assert headers["X-Frame-Options"] == "DENY"
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]
