"""The caller's ACTIVE workspace and their role in it (Phase 15).

A user can belong to several workspaces (WorkspaceMembership). The active one lives in the
session ("use active workspace from session, not profile FK"), falling back to the user's
profile workspace (their last-used one) and then their earliest membership. Every
candidate is re-checked against WorkspaceMembership on each request, so removing someone
takes effect immediately, even for sessions that are already open.
"""

from __future__ import annotations

from django.db import transaction

from apps.workspaces.models import Workspace, WorkspaceMembership, WorkspaceRole

SESSION_KEY = "active_workspace_id"
_CACHE_ATTR = "_invoiceflow_active_membership"

ALL_ROLES = (WorkspaceRole.OWNER, WorkspaceRole.ADMIN, WorkspaceRole.MEMBER)
WRITE_ROLES = (WorkspaceRole.OWNER, WorkspaceRole.ADMIN)
OWNER_ONLY = (WorkspaceRole.OWNER,)


def _django_request(request):
    """The underlying HttpRequest (DRF wraps it); the session and cache live there."""
    return getattr(request, "_request", request)


def active_membership(request) -> WorkspaceMembership | None:
    """The caller's membership in their active workspace, or None (anonymous / no
    workspace). Cached per request."""
    raw = _django_request(request)
    if hasattr(raw, _CACHE_ATTR):
        return getattr(raw, _CACHE_ATTR)
    user = getattr(request, "user", None)
    membership = None
    if user is not None and user.is_authenticated:
        memberships = WorkspaceMembership.objects.select_related("workspace").filter(user=user)
        session = getattr(raw, "session", None)
        wanted = session.get(SESSION_KEY) if session is not None else None
        if wanted:
            membership = memberships.filter(workspace_id=wanted).first()
        if membership is None:
            profile = getattr(user, "profile", None)
            if profile is not None:
                membership = memberships.filter(workspace_id=profile.workspace_id).first()
        if membership is None:
            membership = memberships.order_by("joined_at").first()
        if session is not None:
            if membership is None:
                session.pop(SESSION_KEY, None)
            elif session.get(SESSION_KEY) != str(membership.workspace_id):
                session[SESSION_KEY] = str(membership.workspace_id)
    setattr(raw, _CACHE_ATTR, membership)
    return membership


def active_workspace(request) -> Workspace | None:
    membership = active_membership(request)
    return membership.workspace if membership else None


def active_role(request) -> str | None:
    membership = active_membership(request)
    return membership.role if membership else None


def switch_workspace(request, workspace: Workspace) -> WorkspaceMembership:
    """Make `workspace` active for this session (and the default for future logins).
    The caller must already be a member (WorkspaceMembership.DoesNotExist otherwise)."""
    user = request.user
    membership = WorkspaceMembership.objects.select_related("workspace").get(
        user=user, workspace=workspace
    )
    raw = _django_request(request)
    raw.session[SESSION_KEY] = str(workspace.id)
    profile = getattr(user, "profile", None)
    if profile is not None and profile.workspace_id != workspace.id:
        profile.workspace = workspace
        profile.save(update_fields=["workspace"])
    setattr(raw, _CACHE_ATTR, membership)
    return membership


@transaction.atomic
def rehome_user(user, removed_from: Workspace) -> None:
    """After `user` lost access to `removed_from`, point their profile (default workspace)
    at another workspace they belong to; if they belong to none, give them a fresh, empty
    workspace of their own so they can still log in and use the app."""
    from apps.auth_ext.models import UserProfile
    from apps.workspaces.services import create_workspace

    profile = UserProfile.objects.select_for_update().filter(user=user).first()
    if profile is None or profile.workspace_id != removed_from.id:
        return
    other = (
        WorkspaceMembership.objects.filter(user=user)
        .exclude(workspace=removed_from)
        .order_by("joined_at")
        .first()
    )
    if other is not None:
        profile.workspace_id = other.workspace_id
    else:
        own = create_workspace(name=f"{user.name or user.email}'s workspace")
        WorkspaceMembership.objects.create(workspace=own, user=user, role=WorkspaceRole.OWNER)
        profile.workspace = own
    profile.save(update_fields=["workspace"])
