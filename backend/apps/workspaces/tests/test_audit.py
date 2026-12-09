"""Audit log: model, helper guarantees, wired-up actions and the read-only endpoint."""

from datetime import date
from types import SimpleNamespace
from unittest import mock

import pytest
from django.db import DatabaseError, transaction

from apps.parties.models import Party
from apps.workspaces.audit import diff, entity_type_of, log_action, sanitize_changes
from apps.workspaces.models import AuditLog
from conftest import DEFAULT_PASSWORD

pytestmark = pytest.mark.django_db

URL = "/api/audit-log/"


def entries(**filters):
    return list(AuditLog.objects.filter(**filters).order_by("created_at"))


def pay(client, invoice_id, amount, **extra):
    response = client.post(
        f"/api/invoices/{invoice_id}/payments/",
        {"amount": amount, "payment_date": "2026-12-01", "method": "upi", **extra},
        format="json",
    )
    assert response.status_code == 201, response.json()
    return response.json()["data"]["payment"]


class TestHelper:
    def test_entity_type_is_snake_case(self, party):
        assert entity_type_of(party) == "party"
        from apps.parties.models import CustomFieldDefinition

        assert entity_type_of(CustomFieldDefinition()) == "custom_field_definition"

    def test_secret_keys_dropped_at_any_depth(self):
        cleaned = sanitize_changes(
            {
                "password": "x",
                "new_password": "x",
                "Token": "x",
                "session_key": "x",
                "client_secret": "x",
                "API_KEY": "x",
                "amount": "10.00",
                "nested": {"apiKey": "x", "access_token": "x", "ok": 1},
                "list": [{"password_hash": "x", "kept": True}],
            }
        )
        assert cleaned == {"amount": "10.00", "nested": {"ok": 1}, "list": [{"kept": True}]}

    def test_values_made_json_safe(self, party):
        cleaned = sanitize_changes({"when": date(2026, 12, 1), "id": party.id})
        assert cleaned == {"when": "2026-12-01", "id": str(party.id)}

    def test_diff_only_changed_fields(self):
        assert diff({"a": 1, "b": 2}, {"a": 1, "b": 3, "c": 4}) == {
            "b": {"before": 2, "after": 3},
            "c": {"before": None, "after": 4},
        }

    def test_log_action_never_raises_on_db_error(self, user, party):
        request = SimpleNamespace(user=user)
        with mock.patch.object(AuditLog.objects, "create", side_effect=DatabaseError("db down")):
            assert log_action(request, party, "updated") is None  # no exception propagates

    def test_failure_does_not_poison_outer_transaction(self, user, party):
        request = SimpleNamespace(user=user)
        with transaction.atomic():
            # entity_id=None violates NOT NULL inside the savepoint...
            assert log_action(request, SimpleNamespace(id=None), "updated", entity_type="x") is None
            # ...but the surrounding transaction still works.
            Party.objects.filter(pk=party.pk).update(notes="still fine")
        assert Party.objects.get(pk=party.pk).notes == "still fine"

    def test_missing_profile_never_raises(self, party):
        request = SimpleNamespace(user=SimpleNamespace())
        assert log_action(request, party, "created") is None

    def test_entries_are_immutable(self, user, party):
        entry = log_action(SimpleNamespace(user=user), party, "created")
        entry.action = "tampered"
        with pytest.raises(PermissionError):
            entry.save()
        with pytest.raises(PermissionError):
            entry.delete()
        assert AuditLog.objects.get(pk=entry.pk).action == "created"

    def test_workspace_deletion_still_cascades(self, user, party):
        log_action(SimpleNamespace(user=user), party, "created")
        user.profile.workspace.delete()
        assert not AuditLog.objects.exists()


class TestInvoiceActions:
    def test_upload_and_confirm(self, auth_client, make_confirmed_invoice, user):
        invoice = make_confirmed_invoice(total="1000.00")
        rows = entries(entity_id=invoice["id"])
        assert [r.action for r in rows] == ["created", "confirmed"]
        confirmed = rows[1]
        assert confirmed.entity_type == "invoice" and confirmed.actor == user
        assert confirmed.changes == {"total": "1000.00", "duplicate_warning": False}
        assert confirmed.workspace == user.profile.workspace

    def test_archive_unarchive(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice()
        auth_client.post(f"/api/invoices/{invoice['id']}/archive/")
        auth_client.post(f"/api/invoices/{invoice['id']}/unarchive/")
        actions = [r.action for r in entries(entity_id=invoice["id"])]
        assert actions[-2:] == ["archived", "unarchived"]

    def test_failed_archive_is_not_logged(self, auth_client, upload):
        pending = upload().json()["data"]["invoice_id"]
        assert auth_client.post(f"/api/invoices/{pending}/archive/").status_code == 409
        assert "archived" not in [r.action for r in entries(entity_id=pending)]

    def test_delete_keeps_a_snapshot(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice(invoice_number="INV-77", total="500.00")
        assert auth_client.delete(f"/api/invoices/{invoice['id']}/").status_code == 200
        deleted = entries(entity_id=invoice["id"], action="deleted")[0]
        assert deleted.entity_type == "invoice"
        assert deleted.changes["invoice_number"] == "INV-77"
        assert deleted.changes["total"] == "500.00"
        assert deleted.changes["deleted_documents"] == 1

    def test_confirmed_invoice_edit_logs_only_changed_fields(
        self, auth_client, make_confirmed_invoice
    ):
        invoice = make_confirmed_invoice(total="1000.00", invoice_number="A-1")
        auth_client.put(f"/api/invoices/{invoice['id']}/", {"total": "1200.00"}, format="json")
        updated = entries(entity_id=invoice["id"], action="updated")[0]
        assert updated.changes == {"total": {"before": "1000.00", "after": "1200.00"}}

    def test_review_autosaves_are_not_logged(self, auth_client, upload):
        pending = upload().json()["data"]["invoice_id"]
        auth_client.put(f"/api/invoices/{pending}/", {"total": "10"}, format="json")
        assert [r.action for r in entries(entity_id=pending)] == ["created"]


class TestPaymentActions:
    def test_payment_added(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice(total="1000.00")
        payment = pay(auth_client, invoice["id"], "250.00")
        added = entries(entity_id=payment["id"], action="payment_added")[0]
        assert added.entity_type == "payment"
        assert added.changes == {
            "invoice_id": invoice["id"],
            "amount": "250.00",
            "payment_date": "2026-12-01",
            "method": "upi",
        }

    def test_idempotent_replay_not_logged_twice(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice(total="1000.00")
        key = "11111111-1111-4111-8111-111111111111"
        first = pay(auth_client, invoice["id"], "10.00", idempotency_key=key)
        auth_client.post(
            f"/api/invoices/{invoice['id']}/payments/",
            {
                "amount": "10.00",
                "payment_date": "2026-12-01",
                "method": "upi",
                "idempotency_key": key,
            },
            format="json",
        )
        assert len(entries(entity_id=first["id"], action="payment_added")) == 1

    def test_overpayment_confirmed(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice(total="100.00")
        payment = pay(auth_client, invoice["id"], "150.00", is_overpayment_confirmed=True)
        over = entries(entity_id=payment["id"], action="overpayment_confirmed")
        assert len(over) == 1 and over[0].changes == {"overpaid_by": "50.00"}

    def test_payment_updated_before_after(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice(total="1000.00")
        payment = pay(auth_client, invoice["id"], "100.00")
        auth_client.put(
            f"/api/payments/{payment['id']}/", {"amount": "150.00", "method": "cash"}, format="json"
        )
        updated = entries(entity_id=payment["id"], action="payment_updated")[0]
        assert updated.changes == {
            "before": {"amount": "100.00", "method": "upi"},
            "after": {"amount": "150.00", "method": "cash"},
        }

    def test_payment_deleted(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice(total="1000.00")
        payment = pay(auth_client, invoice["id"], "100.00")
        auth_client.delete(f"/api/payments/{payment['id']}/")
        deleted = entries(entity_id=payment["id"], action="payment_deleted")[0]
        assert deleted.entity_type == "payment"
        assert deleted.changes["amount"] == "100.00"
        assert deleted.changes["payment_date"] == "2026-12-01"

    def test_idempotency_key_never_logged(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice(total="1000.00")
        payment = pay(auth_client, invoice["id"], "100.00")
        auth_client.put(f"/api/payments/{payment['id']}/", {"notes": "x"}, format="json")
        for row in AuditLog.objects.all():
            assert "idempotency" not in str(row.changes)


class TestPartyActions:
    def test_created_updated_archived_deleted(self, auth_client):
        created = auth_client.post(
            "/api/parties/", {"type": "customer", "display_name": "Acme"}, format="json"
        ).json()["data"]
        auth_client.put(
            f"/api/parties/{created['id']}/",
            {"type": "customer", "display_name": "Acme Corp", "phone": "9876543210"},
            format="json",
        )
        auth_client.delete(f"/api/parties/{created['id']}/")  # archive
        auth_client.delete(f"/api/parties/{created['id']}/?hard=true")
        rows = entries(entity_id=created["id"])
        assert [r.action for r in rows] == ["created", "updated", "archived", "deleted"]
        assert rows[0].changes == {"display_name": "Acme", "type": "customer"}
        assert rows[1].changes == {
            "display_name": {"before": "Acme", "after": "Acme Corp"},
            "phone": {"before": "", "after": "9876543210"},
        }
        assert rows[3].changes["display_name"] == "Acme Corp"

    def test_custom_value_changes_logged_by_label(self, auth_client, party, user):
        from apps.parties.models import CustomFieldDefinition

        pan = CustomFieldDefinition.objects.get(
            workspace=user.profile.workspace, label="PAN Number"
        )
        auth_client.put(
            f"/api/parties/{party.id}/",
            {
                "type": "customer",
                "display_name": party.display_name,
                "custom_values": [{"definition_id": str(pan.id), "value_text": "ABCPE1234F"}],
            },
            format="json",
        )
        updated = entries(entity_id=party.id, action="updated")[0]
        assert updated.changes == {"custom:PAN Number": {"before": None, "after": "ABCPE1234F"}}

    def test_no_op_update_not_logged(self, auth_client, party):
        auth_client.put(
            f"/api/parties/{party.id}/",
            {"type": "customer", "display_name": party.display_name},
            format="json",
        )
        assert entries(entity_id=party.id, action="updated") == []


class TestOtherActions:
    def test_custom_field_definition_lifecycle(self, auth_client):
        created = auth_client.post(
            "/api/custom-fields/", {"label": "Region", "field_type": "text"}, format="json"
        ).json()["data"]
        auth_client.put(
            f"/api/custom-fields/{created['id']}/",
            {"label": "Sales Region", "field_type": "text"},
            format="json",
        )
        auth_client.delete(f"/api/custom-fields/{created['id']}/")
        rows = entries(entity_id=created["id"])
        assert [r.entity_type for r in rows] == ["custom_field_definition"] * 3
        assert [r.action for r in rows] == ["created", "updated", "deleted"]

    def test_workspace_settings_change(self, auth_client, user):
        auth_client.put("/api/auth/me/", {"reminder_window_days": 10}, format="json")
        auth_client.put("/api/auth/me/", {"name": "Just my name"}, format="json")  # not workspace
        rows = entries(entity_type="workspace")
        assert len(rows) == 1
        assert rows[0].changes == {"reminder_window_days": {"before": 7, "after": 10}}

    def test_password_change_is_not_logged(self, auth_client):
        from conftest import DEFAULT_PASSWORD

        auth_client.post(
            "/api/auth/password/change/",
            {"old_password": DEFAULT_PASSWORD, "new_password": "An0ther-Secret!"},
            format="json",
        )
        assert not AuditLog.objects.exists()


class TestEndpoint:
    def test_lists_workspace_entries_newest_first(self, auth_client, make_confirmed_invoice, user):
        invoice = make_confirmed_invoice()
        body = auth_client.get(URL).json()["results"]
        assert [e["action"] for e in body][:2] == ["confirmed", "created"]
        first = body[0]
        assert set(first) == {
            "id",
            "entity_type",
            "entity_id",
            "action",
            "actor_name",
            "changes",
            "created_at",
            "invoice_id",
        }
        assert first["entity_id"] == invoice["id"] and first["actor_name"] == user.name

    def test_filters(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice(total="100.00")
        pay(auth_client, invoice["id"], "10.00")
        only_invoices = auth_client.get(URL + "?entity_type=invoice").json()["results"]
        assert {e["entity_type"] for e in only_invoices} == {"invoice"}
        by_action = auth_client.get(URL + "?action=payment_added").json()["results"]
        assert [e["action"] for e in by_action] == ["payment_added"]
        by_id = auth_client.get(URL + f"?entity_id={invoice['id']}").json()["results"]
        assert {e["entity_id"] for e in by_id} == {invoice["id"]}
        assert auth_client.get(URL + "?entity_id=nope").status_code == 422

    def test_paginated_50_per_page(self, auth_client, user, party):
        request = SimpleNamespace(user=user)
        for _ in range(55):
            log_action(request, party, "updated")

        first = auth_client.get(URL).json()
        assert set(first) == {"count", "next", "previous", "results"}
        assert first["count"] == 55 and len(first["results"]) == 50
        assert first["previous"] is None and first["next"].endswith("/api/audit-log/?page=2")

        second = auth_client.get(first["next"]).json()
        assert len(second["results"]) == 5 and second["next"] is None
        assert second["previous"] is not None
        ids = [e["id"] for e in first["results"] + second["results"]]
        assert len(set(ids)) == 55  # no entry on two pages

        assert auth_client.get(URL + "?page=3").status_code == 404

    def test_page_size_param_capped_at_200(self, auth_client, user, party):
        request = SimpleNamespace(user=user)
        for _ in range(205):
            log_action(request, party, "updated")
        assert len(auth_client.get(URL + "?page_size=10").json()["results"]) == 10
        assert len(auth_client.get(URL + "?page_size=500").json()["results"]) == 200

    def test_filters_apply_across_pages(self, auth_client, user, party):
        request = SimpleNamespace(user=user)
        for _ in range(60):
            log_action(request, party, "updated")
        log_action(request, party, "archived")
        body = auth_client.get(URL + "?action=updated&page=2").json()
        assert body["count"] == 60
        assert {e["action"] for e in body["results"]} == {"updated"}
        assert "action=updated" in body["previous"]

    def test_workspace_isolation(self, auth_client, other_client, make_confirmed_invoice):
        make_confirmed_invoice()
        assert other_client.get(URL).json() == {
            "count": 0,
            "next": None,
            "previous": None,
            "results": [],
        }

    def test_read_only_and_auth(self, auth_client, api_client):
        assert api_client.get(URL).status_code == 401
        assert auth_client.post(URL, {}, format="json").status_code == 405
        assert auth_client.delete(URL).status_code == 405


class TestDateRangeFilter:
    def test_entries_outside_range_excluded(self, auth_client, user, party):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        tz = ZoneInfo(user.profile.workspace.timezone)  # Asia/Kolkata
        request = SimpleNamespace(user=user)
        stamps = {
            "early": datetime(2026, 11, 30, 23, 0, tzinfo=tz),
            "first-day": datetime(2026, 12, 1, 0, 30, tzinfo=tz),  # still 30 Nov in UTC
            "last-day": datetime(2026, 12, 5, 23, 59, tzinfo=tz),
            "late": datetime(2026, 12, 6, 0, 1, tzinfo=tz),
        }
        for name, when in stamps.items():
            entry = log_action(request, party, name)
            AuditLog.objects.filter(pk=entry.pk).update(created_at=when)

        def actions(query):
            response = auth_client.get(URL + query)
            assert response.status_code == 200, response.json()
            return {e["action"] for e in response.json()["results"]}

        assert actions("?from_date=2026-12-01&to_date=2026-12-05") == {"first-day", "last-day"}
        assert actions("?from_date=2026-12-06") == {"late"}
        assert actions("?to_date=2026-11-30") == {"early"}

    def test_invalid_dates_are_422(self, auth_client):
        assert auth_client.get(URL + "?from_date=12/01/2026").status_code == 422
        response = auth_client.get(URL + "?from_date=2026-12-05&to_date=2026-12-01")
        assert response.status_code == 422
        assert "to_date" in response.json()["error"]["fields"]


class TestPaymentEntriesLinkToInvoice:
    def test_invoice_id_for_live_and_deleted_payments(self, auth_client, make_confirmed_invoice):
        invoice = make_confirmed_invoice()
        payment = pay(auth_client, invoice["id"], "10.00")
        entries = auth_client.get(URL + "?entity_type=payment").json()["results"]
        assert {e["invoice_id"] for e in entries} == {invoice["id"]}

        auth_client.delete(f"/api/payments/{payment['id']}/")
        entries = auth_client.get(URL + "?entity_type=payment").json()["results"]
        assert {e["action"] for e in entries} == {"payment_added", "payment_deleted"}
        assert {e["invoice_id"] for e in entries} == {invoice["id"]}  # from the recorded entry

        other = auth_client.get(URL + "?entity_type=invoice").json()["results"]
        assert {e["invoice_id"] for e in other} == {None}


class TestLoginIsAudited:
    def test_successful_login_logged_with_ip_only(self, api_client, user):
        response = api_client.post(
            "/api/auth/login/",
            {"email": user.email, "password": DEFAULT_PASSWORD},
            format="json",
            REMOTE_ADDR="203.0.113.7",
        )
        assert response.status_code == 200, response.json()
        entry = AuditLog.objects.get(action="login")
        assert (entry.entity_type, entry.entity_id, entry.actor_id) == ("user", user.id, user.id)
        assert entry.changes == {"ip": "203.0.113.7"}

    def test_failed_login_not_logged(self, api_client, user):
        response = api_client.post(
            "/api/auth/login/", {"email": user.email, "password": "wrong"}, format="json"
        )
        assert response.status_code == 401
        assert not AuditLog.objects.filter(action="login").exists()
