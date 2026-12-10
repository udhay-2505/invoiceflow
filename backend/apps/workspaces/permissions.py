"""Role-based access (Phase 15). Enforced server-side; the frontend only hides buttons.

WorkspaceRolePermission is in DRF's DEFAULT_PERMISSION_CLASSES, so EVERY authenticated
endpoint that doesn't replace permission_classes is checked:

    safe methods (GET/HEAD/OPTIONS)    owner, admin, member
    unsafe methods (POST/PUT/PATCH/…)  owner, admin
    team management                    owner          (views set required_roles)

A view can override with `required_roles` (a tuple, or a dict keyed by HTTP method).
Views about the user rather than the workspace (logout, me, change password, switching
workspace) set `role_exempt = True`. Public views (AllowAny: portals, login, register,
accept-invite) replace permission_classes and so are not role-checked at all.
"""

from __future__ import annotations

from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import SAFE_METHODS, BasePermission

from apps.workspaces.membership import ALL_ROLES, WRITE_ROLES, active_membership
from apps.workspaces.models import WorkspaceMembership

INSUFFICIENT = "Insufficient permissions."


def get_membership(user, workspace) -> WorkspaceMembership | None:
    try:
        return WorkspaceMembership.objects.get(user=user, workspace=workspace)
    except WorkspaceMembership.DoesNotExist:
        return None


def roles_for(view, method: str) -> tuple[str, ...]:
    required = getattr(view, "required_roles", None)
    if isinstance(required, dict):
        required = required.get(method.upper())
    if required:
        return tuple(required)
    return ALL_ROLES if method.upper() in SAFE_METHODS else WRITE_ROLES


class WorkspaceRolePermission(BasePermission):
    message = INSUFFICIENT

    def has_permission(self, request, view) -> bool:
        user = getattr(request, "user", None)
        if user is None or not user.is_authenticated:
            return True  # IsAuthenticated (listed first) answers for anonymous callers
        if getattr(view, "role_exempt", False):
            return True
        membership = active_membership(request)
        if membership is None:
            raise PermissionDenied("You are not a member of any workspace.", code="no_workspace")
        if membership.role not in roles_for(view, request.method):
            raise PermissionDenied(INSUFFICIENT, code="insufficient_role")
        return True


class RoleRequiredMixin:
    """For code paths that need an explicit check beyond the global permission."""

    required_roles = ALL_ROLES  # override in the view

    def check_role(self, request, workspace) -> WorkspaceMembership:
        membership = get_membership(request.user, workspace)
        if not membership or membership.role not in self.required_roles:
            raise PermissionDenied(INSUFFICIENT, code="insufficient_role")
        return membership


def require_role(request, roles) -> WorkspaceMembership:
    """Raise 403 unless the caller's role in the active workspace is one of `roles`."""
    membership = active_membership(request)
    if membership is None or membership.role not in roles:
        raise PermissionDenied(INSUFFICIENT, code="insufficient_role")
    return membership
