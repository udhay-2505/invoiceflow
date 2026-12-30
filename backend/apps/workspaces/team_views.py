"""Team endpoints (Phase 15).

GET    /api/workspaces/                         workspaces the caller belongs to (switcher)
POST   /api/workspaces/switch/                  {workspace_id}: make it the active workspace
GET    /api/workspaces/members/                 members + open invitations (any role)
PATCH  /api/workspaces/members/{membership_id}/ {role}: change a role (owner)
DELETE /api/workspaces/members/{membership_id}/ remove a member (owner)
POST   /api/workspaces/invitations/             {email, role}: invite (owner)
POST   /api/workspaces/invitations/{id}/resend/ new link, email again (owner)
DELETE /api/workspaces/invitations/{id}/        cancel (owner)
GET    /api/accept-invite/{token}/              public preview of an invitation
POST   /api/accept-invite/{token}/              accept (logged in, or create an account)

Roles are enforced by apps.workspaces.permissions.WorkspaceRolePermission via
`required_roles`. Invitation tokens never appear in responses (except the accept link
for the owner when the email couldn't be sent) or in the audit log.
"""

from __future__ import annotations

from django.contrib.auth import login
from django.db import transaction
from rest_framework import serializers, status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.auth_ext.models import User, UserProfile
from apps.auth_ext.serializers import UserSerializer, _validate_password
from apps.auth_ext.views import PublicAPIView
from apps.workspaces import team
from apps.workspaces.audit import log_action
from apps.workspaces.membership import (
    ALL_ROLES,
    OWNER_ONLY,
    active_membership,
    switch_workspace,
)
from apps.workspaces.mixins import get_in_workspace_or_403
from apps.workspaces.models import WorkspaceInvitation, WorkspaceMembership


def error(exc: team.TeamError) -> Response:
    return Response({"error": {"message": exc.message, "code": exc.code}}, status=exc.status)


def member_payload(membership: WorkspaceMembership, me) -> dict:
    user = membership.user
    return {
        "id": str(membership.id),
        "user_id": str(user.id),
        "name": user.name,
        "email": user.email,
        "role": membership.role,
        "joined_at": membership.joined_at.isoformat(),
        "is_you": user.id == me.id,
    }


def invitation_payload(invitation: WorkspaceInvitation) -> dict:
    inviter = invitation.invited_by
    return {
        "id": str(invitation.id),
        "email": invitation.email,
        "role": invitation.role,
        "status": team.invitation_status(invitation),
        "invited_by": (inviter.name or inviter.email) if inviter else None,
        "created_at": invitation.created_at.isoformat(),
    }


# --- workspaces + switcher -----------------------------------------------------------------


class WorkspaceListView(APIView):
    role_exempt = True  # lists only the caller's own memberships

    def get(self, request: Request) -> Response:
        active = active_membership(request)
        memberships = (
            WorkspaceMembership.objects.filter(user=request.user)
            .select_related("workspace")
            .order_by("workspace__name")
        )
        return Response(
            {
                "data": [
                    {
                        "id": str(m.workspace_id),
                        "name": m.workspace.name,
                        "role": m.role,
                        "is_active": active is not None and m.id == active.id,
                    }
                    for m in memberships
                ]
            }
        )


class SwitchWorkspaceSerializer(serializers.Serializer):
    workspace_id = serializers.UUIDField()


class WorkspaceSwitchView(APIView):
    role_exempt = True  # any member may switch to a workspace they belong to

    def post(self, request: Request) -> Response:
        serializer = SwitchWorkspaceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        membership = (
            WorkspaceMembership.objects.select_related("workspace")
            .filter(user=request.user, workspace_id=serializer.validated_data["workspace_id"])
            .first()
        )
        if membership is None:
            return Response(
                {
                    "error": {
                        "message": "You are not a member of that workspace.",
                        "code": "not_a_member",
                    }
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        membership = switch_workspace(request, membership.workspace)
        return Response(
            {"data": UserSerializer(request.user, context={"membership": membership}).data}
        )


# --- members -------------------------------------------------------------------------------


class MemberListView(APIView):
    required_roles = ALL_ROLES  # read-only for members

    def get(self, request: Request) -> Response:
        workspace = active_membership(request).workspace
        members = (
            WorkspaceMembership.objects.filter(workspace=workspace)
            .select_related("user")
            .order_by("joined_at")
        )
        invitations = (
            WorkspaceInvitation.objects.filter(workspace=workspace)
            .exclude(status=WorkspaceInvitation.Status.ACCEPTED)
            .select_related("invited_by")
            .order_by("-created_at")
        )
        return Response(
            {
                "data": {
                    "members": [member_payload(m, request.user) for m in members],
                    "invitations": [invitation_payload(i) for i in invitations],
                }
            }
        )


class RoleSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=["owner", "admin", "member"])


class MemberDetailView(APIView):
    required_roles = OWNER_ONLY

    def _membership(self, request: Request, pk) -> WorkspaceMembership:
        workspace = active_membership(request).workspace
        return get_in_workspace_or_403(
            WorkspaceMembership.objects.select_related("user", "workspace"), pk, workspace
        )

    def patch(self, request: Request, pk) -> Response:
        membership = self._membership(request, pk)
        serializer = RoleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            old, new = team.change_role(membership, serializer.validated_data["role"])
        except team.TeamError as exc:
            return error(exc)
        if old != new:
            log_action(
                request,
                membership,
                "member_role_changed",
                {"user_id": membership.user_id, "role": {"from": old, "to": new}},
            )
        return Response({"data": member_payload(membership, request.user)})

    def delete(self, request: Request, pk) -> Response:
        membership = self._membership(request, pk)
        membership_id, user_id = membership.id, membership.user_id
        try:
            team.remove_member(membership)
        except team.TeamError as exc:
            return error(exc)
        log_action(
            request,
            None,
            "member_removed",
            {"user_id": user_id},
            entity_type="workspace_membership",
            entity_id=membership_id,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- invitations ---------------------------------------------------------------------------


class InviteSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)
    role = serializers.ChoiceField(choices=["admin", "member"])


def send_response(request: Request, result: team.SendResult, code: int) -> Response:
    body = {"invitation": invitation_payload(result.invitation), "email_sent": result.email_sent}
    if not result.email_sent:
        # No email server: the owner can pass the link on themselves.
        body["accept_url"] = team.accept_url(result.invitation.token)
    return Response({"data": body}, status=code)


class InvitationListView(APIView):
    required_roles = OWNER_ONLY

    def post(self, request: Request) -> Response:
        if not request.user.email_verified:
            # An unverified account may belong to someone who registered another person's
            # email (apps.auth_ext.verification): it can't add people until verified.
            return Response(
                {
                    "error": {
                        "message": "Verify your email address before inviting people. "
                        "Use the link we emailed you, or resend it from the banner.",
                        "code": "email_unverified",
                    }
                },
                status=status.HTTP_403_FORBIDDEN,
            )
        serializer = InviteSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        workspace = active_membership(request).workspace
        email, role = serializer.validated_data["email"], serializer.validated_data["role"]
        try:
            result = team.invite(workspace, request.user, email, role)
        except team.TeamError as exc:
            return error(exc)
        # Never the token.
        log_action(
            request, result.invitation, "invitation_sent", {"email": email.lower(), "role": role}
        )
        return send_response(request, result, status.HTTP_201_CREATED)


class InvitationResendView(APIView):
    required_roles = OWNER_ONLY

    def post(self, request: Request, pk) -> Response:
        workspace = active_membership(request).workspace
        invitation = get_in_workspace_or_403(WorkspaceInvitation.objects.all(), pk, workspace)
        try:
            result = team.resend(invitation, request.user)
        except team.TeamError as exc:
            return error(exc)
        log_action(request, result.invitation, "invitation_resent", {"email": invitation.email})
        return send_response(request, result, status.HTTP_200_OK)


class InvitationDetailView(APIView):
    required_roles = OWNER_ONLY

    def delete(self, request: Request, pk) -> Response:
        workspace = active_membership(request).workspace
        invitation = get_in_workspace_or_403(WorkspaceInvitation.objects.all(), pk, workspace)
        invitation_id, email = invitation.id, invitation.email
        invitation.delete()
        log_action(
            request,
            None,
            "invitation_cancelled",
            {"email": email},
            entity_type="workspace_invitation",
            entity_id=invitation_id,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


# --- accepting (public) --------------------------------------------------------------------


class AcceptSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=120)
    last_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    password = serializers.CharField(write_only=True, trim_whitespace=False)


class AcceptInviteView(PublicAPIView):
    throttle_scope = "invite_accept"

    def get(self, request: Request, token: str) -> Response:
        try:
            invitation = team.invitation_for_token(token)
        except team.TeamError as exc:
            return error(exc)
        return Response({"data": team.preview(invitation)})

    def post(self, request: Request, token: str) -> Response:
        with transaction.atomic():
            try:
                invitation = team.invitation_for_token(token, lock=True)
            except team.TeamError as exc:
                return error(exc)
            workspace = invitation.workspace
            if request.user.is_authenticated:
                if request.user.email.lower() != invitation.email.lower():
                    return Response(
                        {
                            "error": {
                                "message": "This invitation was sent to a different email address.",
                                "code": "email_mismatch",
                            }
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                user = request.user
                if not user.email_verified:  # the emailed invitation proves the inbox
                    user.email_verified = True
                    user.save(update_fields=["email_verified", "updated_at"])
            else:
                if User.objects.filter(email__iexact=invitation.email).exists():
                    return Response(
                        {
                            "error": {
                                "message": "An account with this email already exists. "
                                "Log in, then open the invitation link again.",
                                "code": "account_exists",
                            }
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                serializer = AcceptSerializer(data=request.data)
                serializer.is_valid(raise_exception=True)
                name = " ".join(
                    part.strip()
                    for part in (
                        serializer.validated_data["first_name"],
                        serializer.validated_data.get("last_name", ""),
                    )
                    if part and part.strip()
                )
                password = serializer.validated_data["password"]
                try:
                    _validate_password(password, User(email=invitation.email, name=name))
                except serializers.ValidationError as exc:
                    raise serializers.ValidationError({"password": exc.detail}) from exc
                # The invitation was emailed to this address: that proves the inbox.
                user = User.objects.create_user(
                    email=invitation.email.lower(),
                    password=password,
                    name=name,
                    email_verified=True,
                )
                # The invited workspace is their (only, default) workspace.
                UserProfile.objects.create(user=user, workspace=workspace)
            team.join(invitation, user)

        if not request.user.is_authenticated:
            login(request, user, backend="django.contrib.auth.backends.ModelBackend")
        membership = switch_workspace(request, workspace)
        log_action(
            request,
            invitation,
            "invitation_accepted",
            {"email": invitation.email, "role": membership.role},
            workspace=workspace,
        )
        # Session auth: the session cookie set above is the "token"; the frontend just
        # reloads /api/auth/me/.
        return Response({"data": UserSerializer(user, context={"membership": membership}).data})
