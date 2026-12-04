"""Auth business logic: registration and password reset tokens."""

import hashlib
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.auth_ext.models import PasswordResetToken, User, UserProfile
from apps.workspaces.services import create_workspace

logger = logging.getLogger(__name__)


@transaction.atomic
def register_user(*, name: str, email: str, password: str, workspace_name: str) -> User:
    """Create the workspace (with default custom fields), the owner user and their profile."""
    workspace = create_workspace(name=workspace_name)
    user = User.objects.create_user(email=email, password=password, name=name)
    UserProfile.objects.create(user=user, workspace=workspace)
    return user


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def request_password_reset(email: str) -> None:
    """Issue a reset token if the email belongs to an active user.

    MVP: the reset link is logged to the console instead of emailed. The caller always
    gets the same response, so this never reveals whether an account exists.
    """
    user = User.objects.filter(email__iexact=email, is_active=True).first()
    if user is None:
        return

    # Drop this user's stale tokens: only the newest link works.
    PasswordResetToken.objects.filter(user=user).delete()
    token = secrets.token_urlsafe(32)
    PasswordResetToken.objects.create(
        user=user,
        token_hash=hash_token(token),
        expires_at=timezone.now() + timedelta(seconds=settings.PASSWORD_RESET_TIMEOUT),
    )
    link = f"{settings.FRONTEND_URL}/reset-password?token={token}"
    logger.info("Password reset link for user %s: %s", user.id, link)


class InvalidResetToken(Exception):
    pass


@transaction.atomic
def confirm_password_reset(token: str, new_password: str) -> User:
    """Redeem a token and set the new password. Raises InvalidResetToken if unusable."""
    record = (
        PasswordResetToken.objects.select_for_update()
        .select_related("user")
        .filter(token_hash=hash_token(token), used_at__isnull=True)
        .first()
    )
    if record is None or record.expires_at <= timezone.now() or not record.user.is_active:
        raise InvalidResetToken()

    user = record.user
    user.set_password(new_password)  # changes the session hash, so other sessions are logged out
    user.save(update_fields=["password", "updated_at"])
    # Tokens are hard-deleted once redeemed (DATABASE_SCHEMA.md: password_reset_tokens).
    PasswordResetToken.objects.filter(user=user).delete()
    return user
