"""Phase 15: multi-user workspaces, roles, invitations, switching."""

import json
import time
from unittest import mock

import pytest
from django.core import mail
from rest_framework.test import APIClient

from apps.auth_ext.models import User
from apps.parties.models import Party
from apps.workspaces.models import AuditLog, WorkspaceInvitation, WorkspaceMembership

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng-Passw0rd!"
EIGHT_DAYS = 8 * 24 * 3600


@pytest.fixture(autouse=True)
def _locmem_email(settings):
    settings.EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    settings.FRONTEND_URL = "https://app.example.test"
    mail.outbox.clear()


@pytest.fixture
def workspace(user):
    return user.profile.workspace


@pytest.fixture
def add_member(make_user, workspace):
    """A user (with their own workspace) who is also `role` in the owner's workspace,
    logged in with that workspace active."""

    def _add(role: str, email: str):
        other = make_user(email=email, workspace_name=f"{email} own")
        WorkspaceMembership.objects.create(workspace=workspace, user=other, role=role)
        client = APIClient()
        client.force_login(other)
        response = client.post(
            "/api/workspaces/switch/", {"workspace_id": str(workspace.id)}, format="json"
        )
        assert response.status_code == 200, response.json()
        return other, client

    return _add


@pytest.fixture
def admin_client(add_member):
    return add_member("admin", "admin@example.com")[1]


@pytest.fixture
def member_client(add_member):
    return add_member("member", "member@example.com")[1]


def invite(client, email="new@example.com", role="member"):
    return client.post(
        "/api/workspaces/invitations/", {"email": email, "role": role}, format="json"
    )


def token_of(email="new@example.com") -> str:
    return WorkspaceInvitation.objects.get(email=email).token


# --- registration + migration -------------------------------------------------------------


def test_register_creates_owner_membership(user, workspace):
    membership = WorkspaceMembership.objects.get(user=user)
    assert (membership.workspace_id, membership.role) == (workspace.id, "owner")


def test_me_reports_active_workspace_and_role(auth_client, workspace):
    data = auth_client.get("/api/auth/me/").json()["data"]
    assert data["role"] == "owner" and data["workspace"]["id"] == str(workspace.id)


# --- inviting --------------------------------------------------------------------------------


class TestInvite:
    def test_owner_can_invite(self, auth_client, workspace):
        response = invite(auth_client, "New@Example.com", "admin")
        assert response.status_code == 201, response.json()
        data = response.json()["data"]
        assert data["email_sent"] is True and "accept_url" not in data
        assert data["invitation"]["email"] == "new@example.com"
        assert data["invitation"]["role"] == "admin" and data["invitation"]["status"] == "pending"
        invitation = WorkspaceInvitation.objects.get()
        assert invitation.workspace_id == workspace.id
        [message] = mail.outbox
        assert message.to == ["new@example.com"]
        assert message.subject == "Asha Rao invited you to Acme Traders on InvoiceBook"
        link = f"https://app.example.test/accept-invite/{invitation.token}/"
        assert link in message.body and "7 days" in message.body
        assert invitation.token not in response.content.decode()

    def test_admin_cannot_invite(self, admin_client):
        response = invite(admin_client)
        assert response.status_code == 403
        assert not WorkspaceInvitation.objects.exists()

    def test_member_cannot_invite(self, member_client):
        assert invite(member_client).status_code == 403

    def test_rejects_existing_member(self, auth_client, add_member):
        add_member("member", "member@example.com")
        response = invite(auth_client, "MEMBER@example.com")
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "already_member"

    def test_rejects_second_pending_invitation(self, auth_client):
        invite(auth_client)
        response = invite(auth_client)
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "invitation_pending"

    def test_only_admin_or_member_roles(self, auth_client):
        assert invite(auth_client, role="owner").status_code == 422

    def test_console_backend_returns_link_for_owner(self, auth_client, settings):
        settings.EMAIL_BACKEND = "services.email_backends.ConsoleEmailBackend"
        data = invite(auth_client).json()["data"]
        assert data["email_sent"] is False
        assert data["accept_url"].endswith(f"/accept-invite/{token_of()}/")

    def test_audit_never_has_the_token(self, auth_client):
        invite(auth_client)
        entry = AuditLog.objects.get(action="invitation_sent")
        assert entry.changes == {"email": "new@example.com", "role": "member"}
        assert token_of() not in json.dumps(entry.changes)

    def test_resend_replaces_the_token(self, auth_client, api_client):
        invite(auth_client)
        old = token_of()
        invitation = WorkspaceInvitation.objects.get()
        response = auth_client.post(f"/api/workspaces/invitations/{invitation.id}/resend/")
        assert response.status_code == 200
        assert token_of() != old and len(mail.outbox) == 2
        assert api_client.get(f"/api/accept-invite/{old}/").status_code == 400
        assert api_client.get(f"/api/accept-invite/{token_of()}/").status_code == 200

    def test_cancel(self, auth_client, api_client):
        invite(auth_client)
        token = token_of()
        invitation = WorkspaceInvitation.objects.get()
        assert (
            auth_client.delete(f"/api/workspaces/invitations/{invitation.id}/").status_code == 204
        )
        assert not WorkspaceInvitation.objects.exists()
        assert api_client.get(f"/api/accept-invite/{token}/").status_code == 400


# --- accepting -------------------------------------------------------------------------------


class TestAccept:
    def test_preview(self, auth_client, api_client):
        invite(auth_client, role="admin")
        response = api_client.get(f"/api/accept-invite/{token_of()}/")
        assert response.status_code == 200
        assert response.json()["data"] == {
            "workspace_name": "Acme Traders",
            "inviter_name": "Asha Rao",
            "role": "admin",
            "email": "new@example.com",
        }

    def test_expired_after_7_days(self, auth_client, api_client):
        invite(auth_client)
        token = token_of()
        later = time.time() + EIGHT_DAYS
        with mock.patch("django.core.signing.time.time", return_value=later):
            response = api_client.get(f"/api/accept-invite/{token}/")
            assert response.status_code == 400
            assert response.json()["error"]["code"] == "invitation_expired"
            assert (
                api_client.post(f"/api/accept-invite/{token}/", {}, format="json").status_code
                == 400
            )
        assert WorkspaceInvitation.objects.get().status == "expired"

    def test_invalid_token(self, api_client):
        response = api_client.get("/api/accept-invite/garbage/")
        assert response.status_code == 400

    def test_new_user_created_with_membership(self, auth_client, workspace):
        invite(auth_client, "new@example.com", "admin")
        client = APIClient()
        response = client.post(
            f"/api/accept-invite/{token_of()}/",
            {"first_name": "Neha", "last_name": "Kapoor", "password": PASSWORD},
            format="json",
        )
        assert response.status_code == 200, response.json()
        new_user = User.objects.get(email="new@example.com")
        assert new_user.name == "Neha Kapoor" and new_user.check_password(PASSWORD)
        membership = WorkspaceMembership.objects.get(user=new_user)
        assert (membership.workspace_id, membership.role) == (workspace.id, "admin")
        me = client.get("/api/auth/me/").json()["data"]  # logged in by the accept call
        assert me["email"] == "new@example.com" and me["role"] == "admin"
        assert me["workspace"]["id"] == str(workspace.id)
        invitation = WorkspaceInvitation.objects.get()
        assert invitation.status == "accepted" and invitation.accepted_at is not None
        assert AuditLog.objects.filter(action="invitation_accepted").exists()
        # used up
        assert client.get(f"/api/accept-invite/{invitation.token}/").status_code == 400

    def test_new_user_password_is_validated(self, auth_client, api_client):
        invite(auth_client)
        response = api_client.post(
            f"/api/accept-invite/{token_of()}/",
            {"first_name": "Neha", "password": "123"},
            format="json",
        )
        assert response.status_code == 422
        assert "password" in response.json()["error"]["fields"]
        assert not User.objects.filter(email="new@example.com").exists()

    def test_existing_user_with_matching_email_joins(self, auth_client, make_user, workspace):
        existing = make_user(email="new@example.com", workspace_name="Neha's shop")
        invite(auth_client, "new@example.com", "member")
        client = APIClient()
        client.force_login(existing)
        response = client.post(f"/api/accept-invite/{token_of()}/", {}, format="json")
        assert response.status_code == 200, response.json()
        assert set(
            WorkspaceMembership.objects.filter(user=existing).values_list("role", flat=True)
        ) == {"owner", "member"}
        me = client.get("/api/auth/me/").json()["data"]
        assert me["workspace"]["id"] == str(workspace.id) and me["role"] == "member"
        listing = client.get("/api/workspaces/").json()["data"]
        assert {w["name"] for w in listing} == {"Acme Traders", "Neha's shop"}

    def test_existing_user_with_wrong_email_is_400(self, auth_client, make_user):
        someone = make_user(email="someone@example.com", workspace_name="Other")
        invite(auth_client, "new@example.com")
        client = APIClient()
        client.force_login(someone)
        response = client.post(f"/api/accept-invite/{token_of()}/", {}, format="json")
        assert response.status_code == 400
        assert response.json()["error"]["message"] == (
            "This invitation was sent to a different email address."
        )
        assert not WorkspaceMembership.objects.filter(user=someone, role="member").exists()

    def test_anonymous_but_account_exists_is_400(self, auth_client, make_user, api_client):
        make_user(email="new@example.com", workspace_name="Neha's shop")
        invite(auth_client, "new@example.com")
        response = api_client.post(
            f"/api/accept-invite/{token_of()}/",
            {"first_name": "X", "password": PASSWORD},
            format="json",
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "account_exists"


# --- members: roles and removal -----------------------------------------------------------


class TestMembers:
    def test_list_for_every_role(self, member_client):
        data = member_client.get("/api/workspaces/members/").json()["data"]
        assert {m["role"] for m in data["members"]} == {"owner", "member"}
        assert data["invitations"] == []

    def test_cannot_demote_sole_owner(self, auth_client, user):
        own = WorkspaceMembership.objects.get(user=user)
        response = auth_client.patch(
            f"/api/workspaces/members/{own.id}/", {"role": "admin"}, format="json"
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "sole_owner"
        own.refresh_from_db()
        assert own.role == "owner"

    def test_can_demote_self_when_another_owner_exists(self, auth_client, user, add_member):
        other, _ = add_member("member", "second@example.com")
        second = WorkspaceMembership.objects.get(user=other, workspace=user.profile.workspace)
        assert (
            auth_client.patch(
                f"/api/workspaces/members/{second.id}/", {"role": "owner"}, format="json"
            ).status_code
            == 200
        )
        own = WorkspaceMembership.objects.get(user=user, workspace=user.profile.workspace)
        response = auth_client.patch(
            f"/api/workspaces/members/{own.id}/", {"role": "admin"}, format="json"
        )
        assert response.status_code == 200
        entry = AuditLog.objects.filter(action="member_role_changed").order_by("created_at").last()
        assert entry.changes["role"] == {"from": "owner", "to": "admin"}

    def test_cannot_remove_sole_owner(self, auth_client, user):
        own = WorkspaceMembership.objects.get(user=user)
        response = auth_client.delete(f"/api/workspaces/members/{own.id}/")
        assert response.status_code == 409
        assert WorkspaceMembership.objects.filter(pk=own.pk).exists()

    def test_admin_cannot_change_roles_or_remove(self, admin_client, user):
        own = WorkspaceMembership.objects.get(user=user)
        assert (
            admin_client.patch(
                f"/api/workspaces/members/{own.id}/", {"role": "member"}, format="json"
            ).status_code
            == 403
        )
        assert admin_client.delete(f"/api/workspaces/members/{own.id}/").status_code == 403

    def test_removed_member_loses_access_immediately(self, auth_client, add_member, workspace):
        removed, client = add_member("admin", "gone@example.com")
        membership = WorkspaceMembership.objects.get(user=removed, workspace=workspace)
        Party.objects.create(workspace=workspace, type="customer", display_name="Secret Co")
        assert auth_client.delete(f"/api/workspaces/members/{membership.id}/").status_code == 204
        entry = AuditLog.objects.get(action="member_removed")
        assert entry.changes == {"user_id": str(removed.id)}
        # Same session: falls back to their own workspace, never the old one.
        names = [p["display_name"] for p in client.get("/api/parties/").json()["data"]]
        assert "Secret Co" not in names
        me = client.get("/api/auth/me/").json()["data"]
        assert me["workspace"]["id"] != str(workspace.id)

    def test_removed_user_without_other_workspace_gets_a_fresh_one(self, auth_client, workspace):
        invite(auth_client, "only@example.com")
        client = APIClient()
        client.post(
            f"/api/accept-invite/{token_of('only@example.com')}/",
            {"first_name": "Only", "password": PASSWORD},
            format="json",
        )
        only = User.objects.get(email="only@example.com")
        membership = WorkspaceMembership.objects.get(user=only)
        auth_client.delete(f"/api/workspaces/members/{membership.id}/")
        own = WorkspaceMembership.objects.get(user=only)
        assert own.role == "owner" and own.workspace_id != workspace.id
        assert client.get("/api/auth/me/").json()["data"]["workspace"]["id"] == str(
            own.workspace_id
        )

    def test_other_workspace_membership_is_403(self, auth_client, other_user):
        theirs = WorkspaceMembership.objects.get(user=other_user)
        response = auth_client.patch(
            f"/api/workspaces/members/{theirs.id}/", {"role": "member"}, format="json"
        )
        assert response.status_code == 403


# --- role enforcement on data --------------------------------------------------------------


def manual_invoice(client, workspace):
    party = Party.objects.create(workspace=workspace, type="customer", display_name="Zenith")
    return client.post(
        "/api/invoices/manual/",
        {
            "direction": "incoming",
            "party_id": str(party.id),
            "invoice_number": "T-1",
            "invoice_date": "2026-12-01",
            "line_items": [{"description": "Work", "quantity": "1", "unit_price": "100"}],
        },
        format="json",
    )


class TestRoleEnforcement:
    def test_member_cannot_create_invoice(self, member_client, workspace):
        response = manual_invoice(member_client, workspace)
        assert response.status_code == 403
        assert response.json()["error"]["message"] == "Insufficient permissions."

    def test_member_can_read(self, member_client, auth_client, workspace):
        assert manual_invoice(auth_client, workspace).status_code == 201
        listing = member_client.get("/api/invoices/")
        assert listing.status_code == 200 and listing.json()["meta"]["total"] == 1
        assert member_client.get("/api/parties/").status_code == 200
        assert member_client.get("/api/estimates/").status_code == 200
        assert member_client.get("/api/dashboard/summary/").status_code == 200

    def test_member_cannot_write_anything(self, member_client, workspace):
        party = Party.objects.create(workspace=workspace, type="customer", display_name="Zenith")
        assert (
            member_client.post(
                "/api/parties/", {"type": "customer", "display_name": "X"}, format="json"
            ).status_code
            == 403
        )
        assert member_client.delete(f"/api/parties/{party.id}/").status_code == 403
        assert (
            member_client.put(
                "/api/workspace/settings/", {"name": "Hacked"}, format="json"
            ).status_code
            == 403
        )
        assert member_client.get("/api/audit-log/").status_code == 403

    def test_member_can_update_own_name_but_not_workspace_settings(self, member_client):
        assert (
            member_client.put("/api/auth/me/", {"name": "New Name"}, format="json").status_code
            == 200
        )
        assert (
            member_client.put("/api/auth/me/", {"timezone": "UTC"}, format="json").status_code
            == 403
        )

    def test_admin_can_create_invoice(self, admin_client, workspace):
        response = manual_invoice(admin_client, workspace)
        assert response.status_code == 201, response.json()
        assert response.json()["data"]["invoice_number"] == "T-1"

    def test_admin_can_change_settings(self, admin_client, workspace):
        response = admin_client.put("/api/workspace/settings/", {"name": "Acme Two"}, format="json")
        assert response.status_code == 200
        workspace.refresh_from_db()
        assert workspace.name == "Acme Two"


# --- switcher -------------------------------------------------------------------------------


class TestSwitcher:
    def test_switching_changes_the_data_scope(self, add_member, workspace):
        member, client = add_member("admin", "both@example.com")
        own = WorkspaceMembership.objects.get(user=member, role="owner").workspace
        Party.objects.create(workspace=workspace, type="customer", display_name="In Acme")
        Party.objects.create(workspace=own, type="customer", display_name="In Own")
        names = lambda: {p["display_name"] for p in client.get("/api/parties/").json()["data"]}  # noqa: E731
        assert names() == {"In Acme"}
        listing = client.get("/api/workspaces/").json()["data"]
        assert {w["id"]: w["is_active"] for w in listing} == {
            str(workspace.id): True,
            str(own.id): False,
        }
        response = client.post(
            "/api/workspaces/switch/", {"workspace_id": str(own.id)}, format="json"
        )
        assert response.status_code == 200 and response.json()["data"]["role"] == "owner"
        assert names() == {"In Own"}

    def test_cannot_switch_into_a_workspace_you_dont_belong_to(self, auth_client, other_user):
        theirs = other_user.profile.workspace
        response = auth_client.post(
            "/api/workspaces/switch/", {"workspace_id": str(theirs.id)}, format="json"
        )
        assert response.status_code == 403

    def test_member_can_switch(self, member_client, workspace):
        own = WorkspaceMembership.objects.get(user__email="member@example.com", role="owner")
        response = member_client.post(
            "/api/workspaces/switch/", {"workspace_id": str(own.workspace_id)}, format="json"
        )
        assert response.status_code == 200
