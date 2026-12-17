"""Recurring invoices: schedule maths, the API, generate_recurring_invoices, cleanup."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from io import StringIO

import pytest
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from apps.invoices import recurring as service
from apps.invoices.models import Invoice, RecurringInvoice
from apps.invoices.services import workspace_today
from apps.parties.models import Party
from apps.workspaces.models import AuditLog, WorkspaceMembership

URL = "/api/recurring-invoices/"
LINES = [
    {"description": "Retainer", "quantity": "2", "unit_price": "1000.00", "tax_rate_bps": 1800},
    {"description": "Hosting", "quantity": "1", "unit_price": "500.00", "discount_bps": 1000},
]
# 2 x 1000 + 18% = 2360.00; 500 - 10% = 450.00; together 2810.00


# --- schedule maths ------------------------------------------------------------------


class TestScheduleMaths:
    def test_month_end_is_clamped_without_drift(self):
        start = date(2027, 1, 31)
        assert service.occurrence(start, "monthly", 1) == date(2027, 2, 28)
        assert service.occurrence(start, "monthly", 2) == date(2027, 3, 31)
        assert service.occurrence(start, "monthly", 3) == date(2027, 4, 30)

    def test_each_frequency(self):
        start = date(2027, 1, 15)
        assert service.occurrence(start, "weekly", 1) == date(2027, 1, 22)
        assert service.occurrence(start, "quarterly", 1) == date(2027, 4, 15)
        assert service.occurrence(start, "yearly", 1) == date(2028, 1, 15)
        assert service.occurrence(date(2028, 2, 29), "yearly", 1) == date(2029, 2, 28)
        assert service.occurrence(date(2028, 2, 29), "yearly", 4) == date(2032, 2, 29)

    def test_next_occurrence_after(self):
        start = date(2027, 1, 31)
        assert service.next_occurrence_after(start, "monthly", date(2027, 2, 28)) == date(
            2027, 3, 31
        )
        assert service.next_occurrence_after(start, "weekly", start) == date(2027, 2, 7)
        assert service.next_occurrence_after(start, "quarterly", date(2027, 1, 1)) == start

    def test_first_occurrence_on_or_after(self):
        start = date(2027, 1, 10)
        assert service.first_occurrence_on_or_after(start, "monthly", date(2027, 3, 10)) == (
            date(2027, 3, 10)
        )
        assert service.first_occurrence_on_or_after(start, "monthly", date(2027, 3, 11)) == (
            date(2027, 4, 10)
        )
        assert service.first_occurrence_on_or_after(start, "weekly", date(2026, 1, 1)) == start


# --- helpers -------------------------------------------------------------------------


@pytest.fixture
def today(user):
    return workspace_today(user.profile.workspace)


def _create(client, party, **overrides):
    body = {
        "party_id": str(party.id),
        "direction": "incoming",
        "frequency": "monthly",
        "start_date": overrides.pop("start_date"),
        "description": "Monthly retainer",
        "line_items": LINES,
        **overrides,
    }
    return client.post(URL, body, format="json")


def _schedule(auth_client, party, start_date, **overrides) -> RecurringInvoice:
    response = _create(auth_client, party, start_date=start_date.isoformat(), **overrides)
    assert response.status_code == 201, response.json()
    return RecurringInvoice.objects.get(pk=response.json()["data"]["id"])


def _generate(*args) -> str:
    out = StringIO()
    call_command("generate_recurring_invoices", *args, stdout=out, stderr=StringIO())
    return out.getvalue()


# --- API -----------------------------------------------------------------------------


@pytest.mark.django_db
class TestApi:
    def test_create_future_start(self, auth_client, party, today):
        start = today + timedelta(days=5)
        response = _create(auth_client, party, start_date=start.isoformat(), next_date="2020-01-01")
        assert response.status_code == 201, response.json()
        data = response.json()["data"]
        assert data["next_date"] == start.isoformat()  # client's next_date is ignored
        assert data["status"] == "active"
        assert data["total"] == "2810.00"
        assert [line["line_total"] for line in data["line_items"]] == ["2360.00", "450.00"]
        recurring = RecurringInvoice.objects.get(pk=data["id"])
        assert recurring.line_items.first().unit_price_paise == 100000  # integer paise
        assert AuditLog.objects.filter(entity_id=recurring.id, action="created").exists()

    def test_past_start_begins_at_next_occurrence_from_today(self, auth_client, party, today):
        start = today - timedelta(days=20)
        data = _create(auth_client, party, start_date=start.isoformat(), frequency="weekly")
        next_date = date.fromisoformat(data.json()["data"]["next_date"])
        assert today <= next_date < today + timedelta(days=7)
        assert (next_date - start).days % 7 == 0

    @pytest.mark.parametrize(
        ("overrides", "field"),
        [
            ({"end_date": "2027-01-01", "start_date": "2027-02-01"}, "end_date"),
            ({"line_items": [], "start_date": "2027-02-01"}, "line_items"),
            ({"frequency": "daily", "start_date": "2027-02-01"}, "frequency"),
        ],
    )
    def test_validation(self, auth_client, party, overrides, field):
        response = _create(auth_client, party, **overrides)
        assert response.status_code == 422
        assert field in response.json()["error"]["fields"]

    def test_other_workspaces_party_is_403(self, auth_client, other_user):
        theirs = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Theirs"
        )
        assert _create(auth_client, theirs, start_date="2027-02-01").status_code == 403

    def test_workspace_scoping(self, auth_client, other_client, party, today):
        recurring = _schedule(auth_client, party, today)
        assert other_client.get(URL).json()["data"] == []
        assert other_client.get(f"{URL}{recurring.id}/").status_code == 403
        assert other_client.patch(f"{URL}{recurring.id}/", {"is_active": False}).status_code == 403
        assert other_client.delete(f"{URL}{recurring.id}/").status_code == 403
        assert auth_client.get(URL).json()["meta"]["total"] == 1

    def test_pause_and_resume_skips_missed_occurrences(self, auth_client, party, today):
        recurring = _schedule(auth_client, party, today - timedelta(days=21), frequency="weekly")
        response = auth_client.patch(f"{URL}{recurring.id}/", {"is_active": False}, format="json")
        assert response.json()["data"]["status"] == "paused"
        assert AuditLog.objects.filter(entity_id=recurring.id, action="paused").exists()
        assert auth_client.get(f"{URL}?status=paused").json()["meta"]["total"] == 1

        # While paused the schedule fell behind; resuming must not back-fill.
        RecurringInvoice.objects.filter(pk=recurring.pk).update(
            next_date=today - timedelta(days=14)
        )
        response = auth_client.patch(f"{URL}{recurring.id}/", {"is_active": True}, format="json")
        data = response.json()["data"]
        assert data["status"] == "active"
        assert date.fromisoformat(data["next_date"]) >= today

    def test_patch_replaces_lines_and_reschedules(self, auth_client, party, today):
        recurring = _schedule(auth_client, party, today + timedelta(days=3))
        response = auth_client.patch(
            f"{URL}{recurring.id}/",
            {
                "start_date": (today + timedelta(days=10)).isoformat(),
                "line_items": [{"description": "New", "quantity": "1", "unit_price": "99.50"}],
            },
            format="json",
        )
        assert response.status_code == 200, response.json()
        data = response.json()["data"]
        assert data["next_date"] == (today + timedelta(days=10)).isoformat()
        assert data["total"] == "99.50"
        assert recurring.line_items.count() == 1

    def test_end_date_before_existing_start_is_rejected(self, auth_client, party, today):
        recurring = _schedule(auth_client, party, today + timedelta(days=3))
        response = auth_client.patch(
            f"{URL}{recurring.id}/", {"end_date": today.isoformat()}, format="json"
        )
        assert response.status_code == 422

    def test_member_can_read_but_not_write(self, auth_client, make_user, user, party, today):
        recurring = _schedule(auth_client, party, today)
        member = make_user(email="member@example.com", workspace_name="Member's own")
        WorkspaceMembership.objects.create(
            workspace=user.profile.workspace, user=member, role="member"
        )
        client = APIClient()
        client.force_login(member)
        client.post(
            "/api/workspaces/switch/",
            {"workspace_id": str(user.profile.workspace.id)},
            format="json",
        )
        assert client.get(URL).status_code == 200
        assert client.patch(f"{URL}{recurring.id}/", {"is_active": False}).status_code == 403
        assert _create(client, party, start_date=today.isoformat()).status_code == 403

    def test_delete_keeps_generated_invoices(self, auth_client, party, today):
        recurring = _schedule(auth_client, party, today)
        _generate()
        invoice = Invoice.objects.get(recurring_invoice=recurring)
        assert auth_client.delete(f"{URL}{recurring.id}/").status_code == 204
        assert not RecurringInvoice.objects.filter(pk=recurring.pk).exists()
        invoice.refresh_from_db()
        assert invoice.recurring_invoice_id is None
        # Still listed for review even though its schedule is gone.
        pending = auth_client.get(f"{URL}pending-invoices/").json()["data"]
        assert [row["id"] for row in pending] == [str(invoice.id)]


# --- generation ----------------------------------------------------------------------


@pytest.mark.django_db
class TestGenerate:
    def test_generates_pending_invoice_with_computed_lines(self, auth_client, party, today):
        recurring = _schedule(auth_client, party, today)
        output = _generate()

        invoice = Invoice.objects.get(recurring_invoice=recurring)
        assert invoice.review_status == Invoice.ReviewStatus.PENDING_REVIEW
        assert invoice.invoice_date == today
        assert invoice.due_date == today + timedelta(days=30)  # default payment terms
        assert invoice.invoice_number == "INV-0001"
        assert invoice.party_id == party.id
        assert invoice.description == "Monthly retainer"
        assert (invoice.subtotal_paise, invoice.discount_paise) == (250000, 5000)
        assert (invoice.tax_amount_paise, invoice.total_paise) == (36000, 281000)
        lines = list(invoice.line_items.all())
        assert [line.line_total_paise for line in lines] == [236000, 45000]
        assert lines[0].quantity == Decimal("2.000")
        assert "INV-0001" in output and "Generated: 1" in output

        recurring.refresh_from_db()
        assert recurring.next_date == service.add_months(today, 1)
        assert AuditLog.objects.filter(
            entity_id=invoice.id, action="created", changes__source="recurring"
        ).exists()

    def test_rerun_generates_nothing_new(self, auth_client, party, today):
        _schedule(auth_client, party, today)
        _generate()
        assert "Generated: 0" in _generate()
        assert Invoice.objects.count() == 1

    def test_due_date_uses_payment_terms(self, auth_client, party, today):
        recurring = _schedule(auth_client, party, today)
        RecurringInvoice.objects.filter(pk=recurring.pk).update(payment_terms_days=7)
        _generate()
        invoice = Invoice.objects.get(recurring_invoice=recurring)
        assert invoice.due_date == today + timedelta(days=7)

    def test_catches_up_missed_occurrences(self, auth_client, party, today):
        recurring = _schedule(auth_client, party, today - timedelta(days=21), frequency="weekly")
        RecurringInvoice.objects.filter(pk=recurring.pk).update(
            next_date=today - timedelta(days=21)
        )
        _generate()
        dates = sorted(
            Invoice.objects.filter(recurring_invoice=recurring).values_list(
                "invoice_date", flat=True
            )
        )
        assert dates == [today - timedelta(days=d) for d in (21, 14, 7, 0)]
        recurring.refresh_from_db()
        assert recurring.next_date == today + timedelta(days=7)

    def test_respects_end_date(self, auth_client, party, today):
        recurring = _schedule(
            auth_client,
            party,
            today - timedelta(days=14),
            frequency="weekly",
            end_date=(today - timedelta(days=10)).isoformat(),
        )
        RecurringInvoice.objects.filter(pk=recurring.pk).update(
            next_date=today - timedelta(days=14)
        )
        _generate()
        assert Invoice.objects.filter(recurring_invoice=recurring).count() == 1
        recurring.refresh_from_db()
        assert service.status_of(recurring) == "ended"
        assert auth_client.get(f"{URL}{recurring.id}/").json()["data"]["status"] == "ended"

    def test_paused_and_future_schedules_are_skipped(self, auth_client, party, today):
        paused = _schedule(auth_client, party, today)
        auth_client.patch(f"{URL}{paused.id}/", {"is_active": False}, format="json")
        _schedule(auth_client, party, today + timedelta(days=1))
        assert "Generated: 0" in _generate()
        assert not Invoice.objects.exists()

    def test_dry_run_changes_nothing(self, auth_client, party, today):
        recurring = _schedule(auth_client, party, today)
        output = _generate("--dry-run")
        assert "Would generate: 1" in output
        assert not Invoice.objects.exists()
        recurring.refresh_from_db()
        assert recurring.next_date == today

    def test_generated_invoice_can_be_reviewed_and_confirmed(self, auth_client, party, today):
        _schedule(auth_client, party, today)
        _generate()
        pending = auth_client.get(f"{URL}pending-invoices/").json()["data"]
        assert len(pending) == 1 and pending[0]["total"] == "2810.00"
        invoice_id = pending[0]["id"]
        detail = auth_client.get(f"/api/invoices/{invoice_id}/").json()["data"]
        assert detail["documents"] == [] and len(detail["line_items"]) == 2
        # The review form re-saves the amounts as shown: allowed while unchanged.
        response = auth_client.put(
            f"/api/invoices/{invoice_id}/",
            {"party_id": str(party.id), "total": "2810.00"},
            format="json",
        )
        assert response.status_code == 200, response.json()
        assert auth_client.post(f"/api/invoices/{invoice_id}/confirm/").status_code == 200
        assert auth_client.get(f"{URL}pending-invoices/").json()["data"] == []


@pytest.mark.django_db
def test_cleanup_pending_keeps_old_generated_invoices(auth_client, party, today):
    _schedule(auth_client, party, today)
    _generate()
    Invoice.objects.update(created_at=timezone.now() - timedelta(days=3))
    call_command("cleanup_pending", stdout=StringIO())
    assert Invoice.objects.count() == 1
