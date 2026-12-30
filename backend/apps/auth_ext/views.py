"""Auth endpoints under /api/auth/. All use the Django session cookie.

DRF only enforces CSRF for already-authenticated session users, so the anonymous
state-changing endpoints (register, login, password reset) add csrf_protect
explicitly; otherwise a third-party site could log a victim into an attacker's account.

Every anonymous endpoint is rate limited (PublicAPIView: per client IP, plus per email
where an account is named); login also counts wrong passwords per account. See
invoiceflow/utils/throttling.py and settings.RATE_LIMITS.
"""

from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import status
from rest_framework.exceptions import (
    AuthenticationFailed,
    PermissionDenied,
    Throttled,
    ValidationError,
)
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.auth_ext import services, verification
from apps.auth_ext.models import User
from apps.auth_ext.serializers import (
    LoginSerializer,
    MeUpdateSerializer,
    PasswordChangeSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    RegisterSerializer,
    UserSerializer,
)
from apps.workspaces.audit import diff, log_action
from apps.workspaces.membership import WRITE_ROLES, active_membership, active_workspace
from apps.workspaces.permissions import require_role
from invoiceflow.utils.throttling import (
    EmailThrottle,
    FailureCounter,
    ScopedThrottle,
    client_ip,
    email_key,
)


def _user_payload(request: Request, user: User) -> dict:
    """The user plus their active workspace and role in it (Phase 15)."""
    user = User.objects.get(pk=user.pk)  # re-fetch so the response reflects saved state
    membership = active_membership(request)
    if membership is not None:
        membership.workspace.refresh_from_db()
    return UserSerializer(user, context={"membership": membership}).data


class PublicAPIView(APIView):
    """Anonymous endpoint that still requires a valid CSRF token on unsafe methods."""

    permission_classes = [AllowAny]
    throttle_classes = [ScopedThrottle, EmailThrottle]
    throttle_scope = "public"  # views narrow this (e.g. "login")

    @method_decorator(csrf_protect)
    def dispatch(self, request, *args, **kwargs):
        return super().dispatch(request, *args, **kwargs)


class CsrfView(APIView):
    permission_classes = [AllowAny]
    authentication_classes = []

    @method_decorator(ensure_csrf_cookie)
    def get(self, request: Request) -> Response:
        return Response({"csrfToken": get_token(request)})


class RegisterView(PublicAPIView):
    throttle_scope = "register"

    def post(self, request: Request) -> Response:
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.register_user(**serializer.validated_data)
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        # Unverified until the link is used; Google/password reset also verify it.
        verification.send_verification_email(user)
        return Response({"data": _user_payload(request, user)}, status=status.HTTP_201_CREATED)


class LoginView(PublicAPIView):
    throttle_scope = "login"

    def post(self, request: Request) -> Response:
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"].lower()
        failures = FailureCounter("login_failures", email_key(email))
        if failures.blocked():
            raise Throttled(wait=failures.wait)
        user = authenticate(request, username=email, password=serializer.validated_data["password"])
        if user is None:
            failures.record()
            raise AuthenticationFailed("Invalid email or password.", code="invalid_credentials")
        failures.reset()
        login(request, user)
        # Only the client IP: never the password, session key or any token.
        log_action(request, user, "login", {"ip": client_ip(request)})
        return Response({"data": _user_payload(request, user)})


class LogoutView(APIView):
    role_exempt = True  # about the user, not workspace data

    def post(self, request: Request) -> Response:
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    role_exempt = True  # every member may read/update their own name; see put()

    def get(self, request: Request) -> Response:
        return Response({"data": _user_payload(request, request.user)})

    def put(self, request: Request) -> Response:
        workspace = active_workspace(request)
        if workspace is None:
            raise PermissionDenied("You are not a member of any workspace.", code="no_workspace")
        if {"timezone", "reminder_window_days"} & set(request.data or {}):
            require_role(request, WRITE_ROLES)  # workspace settings: owner/admin only
        before = {
            "timezone": workspace.timezone,
            "reminder_window_days": workspace.reminder_window_days,
        }
        serializer = MeUpdateSerializer(
            request.user, data=request.data, context={"workspace": workspace}
        )
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        workspace.refresh_from_db()
        after = {
            "timezone": workspace.timezone,
            "reminder_window_days": workspace.reminder_window_days,
        }
        if changes := diff(before, after):  # workspace settings change (not the user's name)
            log_action(request, workspace, "updated", changes)
        return Response({"data": _user_payload(request, user)})


class PasswordChangeView(APIView):
    role_exempt = True  # about the user, not workspace data
    throttle_scope = "password_change"  # per user: guessing the current password

    def post(self, request: Request) -> Response:
        serializer = PasswordChangeSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = request.user
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password", "updated_at"])
        update_session_auth_hash(request, user)  # keep this session; other sessions are dropped
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasswordResetRequestView(PublicAPIView):
    throttle_scope = "password_reset"
    email_throttle_scope = "password_reset_email"  # no flooding one inbox

    def post(self, request: Request) -> Response:
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.request_password_reset(serializer.validated_data["email"])
        return Response(
            {"data": {"detail": "If that email has an account, a reset link has been sent."}},
            status=status.HTTP_202_ACCEPTED,
        )


class PasswordResetConfirmView(PublicAPIView):
    throttle_scope = "password_reset_confirm"

    def post(self, request: Request) -> Response:
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            services.confirm_password_reset(
                serializer.validated_data["token"], serializer.validated_data["new_password"]
            )
        except services.InvalidResetToken as exc:
            raise ValidationError(
                {"token": ["This reset link is invalid or has expired."]}
            ) from exc
        return Response(status=status.HTTP_204_NO_CONTENT)


class VerifyEmailView(PublicAPIView):
    """POST /api/auth/verify-email/ {token}: the link from the verification email."""

    throttle_scope = "verify_email"

    def post(self, request: Request) -> Response:
        token = request.data.get("token") if hasattr(request.data, "get") else None
        try:
            user = verification.verify_token(token if isinstance(token, str) else "")
        except verification.InvalidVerificationToken as exc:
            raise ValidationError(
                {"token": ["This verification link is invalid or has expired."]}
            ) from exc
        log_action(
            request,
            user,
            "email_verified",
            {"method": "link"},
            workspace=user.profile.workspace,  # the link may be opened logged out
        )
        return Response({"data": {"email": user.email, "email_verified": True}})


class ResendVerificationView(APIView):
    """POST /api/auth/verify-email/resend/: email the logged-in user a new link."""

    role_exempt = True  # about the user, not workspace data
    throttle_scope = "verify_email_resend"

    def post(self, request: Request) -> Response:
        user = request.user
        if user.email_verified:
            return Response({"data": {"email_verified": True, "sent": False}})
        sent = verification.send_verification_email(user)
        return Response(
            {"data": {"email_verified": False, "sent": sent}}, status=status.HTTP_202_ACCEPTED
        )
