"""Auth endpoints under /api/auth/. All use the Django session cookie.

DRF only enforces CSRF for already-authenticated session users, so the anonymous
state-changing endpoints (register, login, password reset) add csrf_protect
explicitly; otherwise a third-party site could log a victim into an attacker's account.
"""

from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, ValidationError
from rest_framework.permissions import AllowAny
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.auth_ext import services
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


def _user_payload(user: User) -> dict:
    # Re-fetch with the profile/workspace joined so the response reflects saved state.
    user = User.objects.select_related("profile__workspace").get(pk=user.pk)
    return UserSerializer(user).data


class PublicAPIView(APIView):
    """Anonymous endpoint that still requires a valid CSRF token on unsafe methods."""

    permission_classes = [AllowAny]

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
    def post(self, request: Request) -> Response:
        serializer = RegisterSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = services.register_user(**serializer.validated_data)
        login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        return Response({"data": _user_payload(user)}, status=status.HTTP_201_CREATED)


class LoginView(PublicAPIView):
    def post(self, request: Request) -> Response:
        serializer = LoginSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        user = authenticate(
            request,
            username=serializer.validated_data["email"].lower(),
            password=serializer.validated_data["password"],
        )
        if user is None:
            raise AuthenticationFailed("Invalid email or password.", code="invalid_credentials")
        login(request, user)
        # Only the client IP: never the password, session key or any token.
        log_action(request, user, "login", {"ip": request.META.get("REMOTE_ADDR")})
        return Response({"data": _user_payload(user)})


class LogoutView(APIView):
    def post(self, request: Request) -> Response:
        logout(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    def get(self, request: Request) -> Response:
        return Response({"data": _user_payload(request.user)})

    def put(self, request: Request) -> Response:
        workspace = request.user.profile.workspace
        before = {
            "timezone": workspace.timezone,
            "reminder_window_days": workspace.reminder_window_days,
        }
        serializer = MeUpdateSerializer(request.user, data=request.data)
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        workspace.refresh_from_db()
        after = {
            "timezone": workspace.timezone,
            "reminder_window_days": workspace.reminder_window_days,
        }
        if changes := diff(before, after):  # workspace settings change (not the user's name)
            log_action(request, workspace, "updated", changes)
        return Response({"data": _user_payload(user)})


class PasswordChangeView(APIView):
    def post(self, request: Request) -> Response:
        serializer = PasswordChangeSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        user = request.user
        user.set_password(serializer.validated_data["new_password"])
        user.save(update_fields=["password", "updated_at"])
        update_session_auth_hash(request, user)  # keep this session; other sessions are dropped
        return Response(status=status.HTTP_204_NO_CONTENT)


class PasswordResetRequestView(PublicAPIView):
    def post(self, request: Request) -> Response:
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.request_password_reset(serializer.validated_data["email"])
        return Response(
            {"data": {"detail": "If that email has an account, a reset link has been sent."}},
            status=status.HTTP_202_ACCEPTED,
        )


class PasswordResetConfirmView(PublicAPIView):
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
