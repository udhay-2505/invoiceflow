"""POST /api/auth/google/: sign in or sign up with a Google ID token.

The frontend gets the ID token ("credential") from Google Identity Services and posts it
here. We verify its signature, issuer, expiry and audience (our client ID) with Google's
library, then log the user in with the same Django session cookie and response body as
/api/auth/login/. A first-time Google user gets an account and a workspace, like /register/;
their password is unusable until they set one through "Forgot password".

Google proves the inbox, so the account becomes email_verified. An existing account that
wasn't verified yet is *claimed* (apps.auth_ext.verification.claim_account): its password
stops working and its client-portal links are revoked, so whoever registered the email
first can't keep access (account pre-hijacking). Rate limited per client IP.
"""

import logging

from django.conf import settings
from django.contrib.auth import login
from google.auth.exceptions import GoogleAuthError, TransportError
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from rest_framework import exceptions, status
from rest_framework.request import Request
from rest_framework.response import Response

from apps.auth_ext import services, verification
from apps.auth_ext.models import User
from apps.auth_ext.views import PublicAPIView, _user_payload
from apps.workspaces.audit import log_action
from invoiceflow.utils.throttling import client_ip

logger = logging.getLogger(__name__)

MAX_CREDENTIAL_LENGTH = 8192  # a Google ID token is ~1-2 KB


class GoogleSignInUnavailable(exceptions.APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Google sign-in isn't available right now."
    default_code = "google_unavailable"


def _verify(credential: str) -> dict:
    client_id = settings.SOCIAL_AUTH_GOOGLE_OAUTH2_KEY
    if not client_id:
        # Never verify without an audience: the library would then accept a token
        # issued to any other site's client ID.
        raise GoogleSignInUnavailable()
    try:
        return id_token.verify_oauth2_token(credential, google_requests.Request(), client_id)
    except TransportError as exc:
        logger.warning("Google sign-in: couldn't fetch Google's certificates: %s", exc)
        raise GoogleSignInUnavailable() from exc
    except (ValueError, GoogleAuthError) as exc:
        raise exceptions.AuthenticationFailed(
            "Google sign-in failed. Please try again.", code="invalid_google_token"
        ) from exc


class GoogleAuthView(PublicAPIView):
    """Anonymous, but CSRF-checked like /login/ (see PublicAPIView)."""

    throttle_scope = "google"

    def post(self, request: Request) -> Response:
        credential = request.data.get("credential")
        if (
            not isinstance(credential, str)
            or not credential
            or len(credential) > MAX_CREDENTIAL_LENGTH
        ):
            raise exceptions.ValidationError({"credential": ["A Google credential is required."]})

        claims = _verify(credential)
        email = (claims.get("email") or "").strip().lower()
        if not email or claims.get("email_verified") is not True:
            raise exceptions.AuthenticationFailed(
                "Your Google account's email address isn't verified.",
                code="google_email_unverified",
            )

        user = User.objects.filter(email=email).first()
        created = user is None
        if created:
            name = (claims.get("name") or "").strip()[:255] or email.split("@")[0]
            user = services.register_user(
                name=name,
                email=email,
                password=None,
                workspace_name=f"{name}'s workspace"[:255],
                email_verified=True,
            )
        elif not user.is_active:
            raise exceptions.AuthenticationFailed(
                "This account is disabled.", code="account_disabled"
            )
        elif verification.claim_account(user, drop_password=True):
            log_action(
                request,
                user,
                "account_claimed",
                {"method": "google"},
                workspace=user.profile.workspace,
            )

        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        log_action(request, user, "login", {"ip": client_ip(request), "method": "google"})
        return Response(
            {"data": _user_payload(request, user)},
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK,
        )


google_auth = GoogleAuthView.as_view()
