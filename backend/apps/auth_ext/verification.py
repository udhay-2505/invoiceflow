"""Email verification and account claiming (security audit #1: account pre-hijacking).

Registration doesn't prove the registrant owns the email address. Without this, someone
could register victim@company.com with their own password and wait: when the victim
later used "Sign in with Google" (which matches accounts by email), they would land in
that account, and the attacker could still log in with the password.

So every user has `email_verified`. It becomes True through proof of the inbox: the link
emailed at registration (verify_token), Google sign-in with a verified email, a password
reset, or an emailed invitation. Until then the account can't invite people. The first
time an unverified account is reached through Google or a password reset it is
*claimed* (claim_account): client-portal links its workspaces handed out are revoked
(an attacker could have shared one to keep watching a client's invoices), and for
Google the old password stops working. Either way the password hash changes, which ends
every other session.
"""

from __future__ import annotations

import logging
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction

from apps.auth_ext.models import User

logger = logging.getLogger(__name__)

SALT = "invoiceflow.verify-email"
MAX_AGE = timedelta(days=3)


class InvalidVerificationToken(Exception):
    pass


def make_token(user: User) -> str:
    """URL-safe and signed. The email is part of the value: changing it invalidates
    older links."""
    return signing.dumps({"u": str(user.pk), "e": user.email}, salt=SALT, compress=True)


def verification_url(token: str) -> str:
    return f"{settings.FRONTEND_URL}/verify-email?token={token}"


def send_verification_email(user: User) -> bool:
    """Email `user` a verification link. A failure is logged, never raised."""
    from apps.workspaces.email import render_email, send_email

    url = verification_url(make_token(user))
    context = {
        "subject": "Verify your InvoiceBook email address",
        "business": {"name": "InvoiceBook", "logo_url": None, "email": ""},
        "verify_url": url,
        "expires_in": "3 days",
        "name": user.name,
    }
    try:
        html, text = render_email("verify_email", context)
        send_email(user.email, context["subject"], html, text)
    except Exception:  # noqa: BLE001 — sending must never break registration
        logger.exception("Verification email to user %s failed", user.pk)
        return False
    if settings.DEBUG:
        logger.info("Email verification link for user %s: %s", user.pk, url)
    return True


@transaction.atomic
def verify_token(token: str) -> User:
    """Mark the account behind a valid link verified; InvalidVerificationToken otherwise."""
    try:
        value = signing.loads(token, salt=SALT, max_age=MAX_AGE)
    except signing.BadSignature as exc:  # includes SignatureExpired
        raise InvalidVerificationToken() from exc
    if not isinstance(value, dict):
        raise InvalidVerificationToken()
    user = (
        User.objects.select_for_update()
        .filter(pk=value.get("u"), email__iexact=value.get("e") or "", is_active=True)
        .first()
    )
    if user is None:
        raise InvalidVerificationToken()
    if not user.email_verified:
        user.email_verified = True
        user.save(update_fields=["email_verified", "updated_at"])
    return user


def claim_account(user: User, *, drop_password: bool) -> bool:
    """First proof of the inbox for an unverified account (see module docstring).
    Returns whether anything was claimed. The caller saves a password change itself
    when drop_password is False (password reset sets the new one)."""
    if user.email_verified:
        return False
    from apps.parties.models import Party
    from apps.workspaces.models import WorkspaceMembership, WorkspaceRole

    owned = WorkspaceMembership.objects.filter(user=user, role=WorkspaceRole.OWNER).values(
        "workspace_id"
    )
    revoked = (
        Party.objects.filter(workspace_id__in=owned)
        .exclude(portal_token="")
        .update(portal_token="")
    )
    user.email_verified = True
    fields = ["email_verified", "updated_at"]
    if drop_password:
        user.set_unusable_password()  # changes the session hash: other sessions end
        fields.append("password")
    user.save(update_fields=fields)
    logger.info("Unverified account %s claimed (%d client-portal links revoked)", user.pk, revoked)
    return True
