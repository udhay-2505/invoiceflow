"""Team management (Phase 15): members, invitations, accepting an invitation.

Invitation tokens are TimestampSigner tokens (7 days) over the invitation id, stored on the
row; resending issues a new one, so only the latest link works. Tokens are never logged
or written to the audit log.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.workspaces import portal
from apps.workspaces.email import render_email, send_email
from apps.workspaces.membership import rehome_user
from apps.workspaces.models import (
    Workspace,
    WorkspaceInvitation,
    WorkspaceMembership,
    WorkspaceRole,
)

SALT = "invoiceflow.workspace-invitation"
INVITE_MAX_AGE = timedelta(days=7)
INVITABLE_ROLES = (WorkspaceRole.ADMIN, WorkspaceRole.MEMBER)


class TeamError(Exception):
    """A rule was broken; carries the API status and error code."""

    def __init__(self, message: str, code: str, status: int = 409):
        super().__init__(message)
        self.message, self.code, self.status = message, code, status


class InvalidInvitation(TeamError):
    def __init__(self, expired: bool = True):
        super().__init__(
            "This invitation has expired." if expired else "This invitation link is not valid.",
            "invitation_expired" if expired else "invitation_invalid",
            400,
        )


def accept_url(token: str) -> str:
    return f"{settings.FRONTEND_URL}/accept-invite/{token}/"


# --- members -------------------------------------------------------------------------------


def _owner_count(workspace: Workspace) -> int:
    return WorkspaceMembership.objects.filter(workspace=workspace, role=WorkspaceRole.OWNER).count()


def _is_sole_owner(membership: WorkspaceMembership) -> bool:
    return membership.role == WorkspaceRole.OWNER and _owner_count(membership.workspace) <= 1


@transaction.atomic
def change_role(membership: WorkspaceMembership, role: str) -> tuple[str, str]:
    """Returns (old, new). The last owner can't be demoted (409)."""
    if role not in WorkspaceRole.values:
        raise TeamError("Choose owner, admin or member.", "invalid_role", 422)
    # Lock the workspace's owner rows so two concurrent demotions can't leave zero owners.
    list(
        WorkspaceMembership.objects.select_for_update().filter(
            workspace=membership.workspace, role=WorkspaceRole.OWNER
        )
    )
    old = membership.role
    if old == role:
        return old, role
    if _is_sole_owner(membership):
        raise TeamError(
            "The workspace needs at least one owner. Make someone else an owner first.",
            "sole_owner",
        )
    membership.role = role
    membership.save(update_fields=["role"])
    return old, role


@transaction.atomic
def remove_member(membership: WorkspaceMembership) -> None:
    """Delete the membership. The last owner can't be removed (409). The removed user's
    default workspace moves elsewhere (see membership.rehome_user)."""
    list(
        WorkspaceMembership.objects.select_for_update().filter(
            workspace=membership.workspace, role=WorkspaceRole.OWNER
        )
    )
    if _is_sole_owner(membership):
        raise TeamError(
            "The workspace needs at least one owner. Make someone else an owner first.",
            "sole_owner",
        )
    user, workspace = membership.user, membership.workspace
    membership.delete()
    rehome_user(user, workspace)


# --- invitations ---------------------------------------------------------------------------


def invitation_status(invitation: WorkspaceInvitation) -> str:
    """pending | accepted | expired, checking the token's age (status is updated lazily)."""
    if invitation.status != WorkspaceInvitation.Status.PENDING:
        return invitation.status
    try:
        portal.object_id_for(SALT, invitation.token, INVITE_MAX_AGE)
    except portal.InvalidToken:
        return WorkspaceInvitation.Status.EXPIRED
    return invitation.status


@dataclass
class SendResult:
    invitation: WorkspaceInvitation
    email_sent: bool


def _send(invitation: WorkspaceInvitation, inviter) -> bool:
    workspace = invitation.workspace
    inviter_name = inviter.name or inviter.email
    subject = f"{inviter_name} invited you to {workspace.name} on InvoiceFlow"
    context = {
        "subject": subject,
        # The logo would be an authenticated/localhost URL here, so the header is text.
        "business": {"name": workspace.name, "logo_url": None, "email": ""},
        "inviter_name": inviter_name,
        "workspace_name": workspace.name,
        "role_label": "an Admin" if invitation.role == WorkspaceRole.ADMIN else "a Member",
        # The link IS the invitation, so it's included even on a localhost FRONTEND_URL.
        "accept_url": accept_url(invitation.token),
    }
    html, text = render_email("workspace_invitation", context)
    result = send_email(invitation.email, subject, html, text, reply_to=inviter.email or None)
    return bool(result.get("sent"))


@transaction.atomic
def invite(workspace: Workspace, inviter, email: str, role: str) -> SendResult:
    email = email.strip().lower()
    if role not in INVITABLE_ROLES:
        raise TeamError("Invite people as an admin or a member.", "invalid_role", 422)
    if WorkspaceMembership.objects.filter(workspace=workspace, user__email__iexact=email).exists():
        raise TeamError("This person is already a member of the workspace.", "already_member")
    existing = (
        WorkspaceInvitation.objects.select_for_update()
        .filter(workspace=workspace, email__iexact=email)
        .first()
    )
    if existing and invitation_status(existing) == WorkspaceInvitation.Status.PENDING:
        raise TeamError(
            "This email already has a pending invitation. Resend it instead.",
            "invitation_pending",
        )
    # An old accepted/expired invitation for this email (e.g. a removed member) is reused,
    # since (workspace, email) is unique.
    invitation = existing or WorkspaceInvitation(workspace=workspace, email=email)
    invitation.role = role
    invitation.invited_by = inviter
    invitation.status = WorkspaceInvitation.Status.PENDING
    invitation.accepted_at = None
    invitation.token = portal.make_token(SALT, invitation.id)  # id is set on instantiation
    if existing:
        invitation.created_at = timezone.now()
    invitation.save()
    return SendResult(invitation, _send(invitation, inviter))


@transaction.atomic
def resend(invitation: WorkspaceInvitation, inviter) -> SendResult:
    invitation = WorkspaceInvitation.objects.select_for_update().get(pk=invitation.pk)
    if invitation.status == WorkspaceInvitation.Status.ACCEPTED:
        raise TeamError("This invitation was already accepted.", "invitation_accepted")
    invitation.token = portal.make_token(SALT, invitation.id)  # old links stop working
    invitation.status = WorkspaceInvitation.Status.PENDING
    invitation.invited_by = inviter
    invitation.save(update_fields=["token", "status", "invited_by"])
    return SendResult(invitation, _send(invitation, inviter))


def invitation_for_token(token: str, *, lock: bool = False) -> WorkspaceInvitation:
    """The pending invitation behind a valid, current, unexpired token (InvalidInvitation
    otherwise). An expired one is marked expired."""
    try:
        invitation_id = portal.object_id_for(SALT, token, INVITE_MAX_AGE)
    except portal.InvalidToken:
        expired = WorkspaceInvitation.objects.filter(token=token).first()
        if expired is not None and expired.status == WorkspaceInvitation.Status.PENDING:
            expired.status = WorkspaceInvitation.Status.EXPIRED
            expired.save(update_fields=["status"])
        raise InvalidInvitation(expired=expired is not None) from None
    qs = WorkspaceInvitation.objects.select_related("workspace", "invited_by")
    if lock:
        qs = qs.select_for_update(of=("self",))
    invitation = qs.filter(pk=invitation_id, token=token).first()
    if invitation is None:
        raise InvalidInvitation(expired=False)
    if invitation.status == WorkspaceInvitation.Status.ACCEPTED:
        raise TeamError("This invitation was already accepted.", "invitation_accepted", 400)
    if invitation.status != WorkspaceInvitation.Status.PENDING:
        raise InvalidInvitation()
    return invitation


def preview(invitation: WorkspaceInvitation) -> dict:
    inviter = invitation.invited_by
    return {
        "workspace_name": invitation.workspace.name,
        "inviter_name": (inviter.name or inviter.email) if inviter else None,
        "role": invitation.role,
        "email": invitation.email,
    }


def join(invitation: WorkspaceInvitation, user) -> WorkspaceMembership:
    """Add `user` to the invitation's workspace (or keep an existing membership) and mark
    the invitation accepted. Caller holds the invitation lock."""
    try:
        with transaction.atomic():
            membership, _ = WorkspaceMembership.objects.get_or_create(
                workspace=invitation.workspace,
                user=user,
                defaults={"role": invitation.role, "invited_by": invitation.invited_by},
            )
    except IntegrityError:
        membership = WorkspaceMembership.objects.get(workspace=invitation.workspace, user=user)
    invitation.status = WorkspaceInvitation.Status.ACCEPTED
    invitation.accepted_at = timezone.now()
    invitation.save(update_fields=["status", "accepted_at"])
    return membership
