"""Auth serializers. Passwords are write-only and never appear in any response."""

from zoneinfo import available_timezones

from django.conf import settings
from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from apps.auth_ext.models import User
from apps.workspaces.models import Workspace


def _validate_password(password: str, user: User | None = None) -> str:
    try:
        password_validation.validate_password(password, user)
    except DjangoValidationError as exc:
        raise serializers.ValidationError(list(exc.messages)) from exc
    return password


class WorkspaceSerializer(serializers.ModelSerializer):
    # The structured address (Phase 11) as one display string, for compatibility.
    address = serializers.CharField(source="full_address", read_only=True)

    class Meta:
        model = Workspace
        fields = [
            "id",
            "name",
            "legal_name",
            "gstin",
            "address",
            "default_currency",
            "default_payment_terms_days",
            "default_tax_rate_bps",
            "timezone",
            "reminder_window_days",
        ]
        read_only_fields = fields


class UserSerializer(serializers.ModelSerializer):
    """The logged-in user, their ACTIVE workspace and their role in it (Phase 15).
    Needs context["membership"] (apps.workspaces.membership.active_membership)."""

    workspace = serializers.SerializerMethodField()
    role = serializers.SerializerMethodField()
    features = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            "id",
            "email",
            "email_verified",
            "name",
            "phone",
            "role",
            "workspace",
            "features",
        ]
        read_only_fields = fields

    def get_workspace(self, user: User) -> dict | None:
        membership = self.context.get("membership")
        return WorkspaceSerializer(membership.workspace).data if membership else None

    def get_features(self, user: User) -> dict:
        """Server-side feature flags the UI needs (it hides what's switched off)."""
        return {"ai_consultant": settings.AI_CONSULTANT_ENABLED}

    def get_role(self, user: User) -> str | None:
        membership = self.context.get("membership")
        return membership.role if membership else None


class RegisterSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=255)
    email = serializers.EmailField(max_length=255)
    password = serializers.CharField(write_only=True, trim_whitespace=False)
    workspace_name = serializers.CharField(max_length=255)

    def validate_email(self, value: str) -> str:
        value = value.lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("An account with this email already exists.")
        return value

    def validate(self, attrs: dict) -> dict:
        candidate = User(email=attrs["email"], name=attrs["name"])
        try:
            _validate_password(attrs["password"], candidate)
        except serializers.ValidationError as exc:
            raise serializers.ValidationError({"password": exc.detail}) from exc
        return attrs


class LoginSerializer(serializers.Serializer):
    email = serializers.EmailField()
    password = serializers.CharField(write_only=True, trim_whitespace=False)


class MeUpdateSerializer(serializers.Serializer):
    """PUT /api/auth/me/: user's name plus workspace timezone and reminder window."""

    name = serializers.CharField(max_length=255, required=False)
    timezone = serializers.CharField(max_length=100, required=False)
    reminder_window_days = serializers.IntegerField(min_value=1, max_value=365, required=False)

    def validate_timezone(self, value: str) -> str:
        if value not in available_timezones():
            raise serializers.ValidationError("Unknown timezone.")
        return value

    def update(self, user: User, validated_data: dict) -> User:
        if "name" in validated_data:
            user.name = validated_data["name"]
            user.save(update_fields=["name", "updated_at"])

        workspace = self.context["workspace"]  # the caller's active workspace
        workspace_fields = [f for f in ("timezone", "reminder_window_days") if f in validated_data]
        if workspace_fields:
            for field in workspace_fields:
                setattr(workspace, field, validated_data[field])
            workspace.save(update_fields=[*workspace_fields, "updated_at"])
        return user


class PasswordChangeSerializer(serializers.Serializer):
    old_password = serializers.CharField(write_only=True, trim_whitespace=False)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_old_password(self, value: str) -> str:
        if not self.context["request"].user.check_password(value):
            raise serializers.ValidationError("Current password is incorrect.")
        return value

    def validate_new_password(self, value: str) -> str:
        return _validate_password(value, self.context["request"].user)


class PasswordResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField()


class PasswordResetConfirmSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=255)
    new_password = serializers.CharField(write_only=True, trim_whitespace=False)

    def validate_new_password(self, value: str) -> str:
        return _validate_password(value)
