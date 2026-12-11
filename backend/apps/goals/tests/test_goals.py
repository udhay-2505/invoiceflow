"""Phase 17D: services/goals.py and the goals API."""

from datetime import date, timedelta
from unittest import mock

import pytest
from rest_framework.test import APIClient

from apps.invoices.models import Invoice
from apps.parties.models import Party
from apps.payments.models import Payment
from apps.workspaces.models import AuditLog, FinancialGoal, WorkspaceMembership
from services import goals

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 11)


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY):
        yield


@pytest.fixture
def ws(user):
    return user.profile.workspace


@pytest.fixture
def invoice(ws, user):
    counter = iter(range(1, 10_000))
    parties = {}

    def _make(total, on, *, due=None, paid_on=None, party="Acme"):
        if party not in parties:
            parties[party] = Party.objects.create(workspace=ws, type="customer", display_name=party)
        inv = Invoice.objects.create(
            workspace=ws,
            party=parties[party],
            direction="incoming",
            invoice_number=f"INV-{next(counter):03d}",
            invoice_date=on,
            due_date=due,
            total_paise=total,
            review_status="confirmed",
            created_by=user,
        )
        if paid_on:
            Payment.objects.create(
                workspace=ws, invoice=inv, amount_paise=total, payment_date=paid_on, method="upi"
            )
        return inv

    return _make


def goal(ws, goal_type, target, start, end, period="monthly"):
    return FinancialGoal.objects.create(
        workspace=ws,
        goal_type=goal_type,
        label=f"{goal_type} goal",
        target_value_paise=target,
        period=period,
        start_date=start,
        end_date=end,
    )


class TestProgress:
    def test_monthly_revenue_60_percent_through_with_70_percent_is_on_track(self, ws, invoice):
        g = goal(ws, "monthly_revenue", 1_000_000, date(2026, 12, 1), date(2026, 12, 31))
        invoice(700_000, date(2026, 12, 5))
        day = date(2026, 12, 19)  # 19 of 31 days ≈ 61%

        p = goals.compute_goal_progress(ws.id, g, today=day)

        assert p["current_value_paise"] == 700_000
        assert p["progress_percent"] == 70.0
        assert p["projected_value_paise"] == round(700_000 * 31 / 19)
        assert p["on_track"] is True
        assert p["is_achieved"] is False
        assert p["days_remaining"] == 12
        assert p["status"] == "on_track"

    def test_monthly_revenue_behind(self, ws, invoice):
        g = goal(ws, "monthly_revenue", 1_000_000, date(2026, 12, 1), date(2026, 12, 31))
        invoice(300_000, date(2026, 12, 5))

        p = goals.compute_goal_progress(ws.id, g, today=date(2026, 12, 19))

        assert p["on_track"] is False
        assert p["status"] == "behind"

    def test_annual_revenue_achieved_when_current_reaches_target(self, ws, invoice):
        g = goal(ws, "annual_revenue", 500_000, date(2026, 4, 1), date(2027, 3, 31), "annual")
        invoice(300_000, date(2026, 6, 1))
        invoice(200_000, date(2026, 11, 1))
        invoice(999_999, date(2026, 3, 31))  # before the goal period

        p = goals.compute_goal_progress(ws.id, g)

        assert p["current_value_paise"] == 500_000
        assert p["is_achieved"] is True
        assert p["progress_percent"] == 100.0
        assert p["status"] == "achieved"

    def test_overdue_reduction_progress(self, ws, invoice):
        g = goal(ws, "overdue_reduction", 100_000, date(2026, 12, 1), date(2026, 12, 31))
        invoice(25_000, date(2026, 10, 1), due=date(2026, 11, 1))  # overdue
        invoice(90_000, date(2026, 12, 1), due=date(2026, 12, 20))  # not due yet

        p = goals.compute_goal_progress(ws.id, g)

        assert p["current_value_paise"] == 25_000
        assert p["is_achieved"] is True
        assert p["progress_percent"] == 75.0
        assert p["on_track"] is True

    def test_overdue_above_target_is_not_achieved(self, ws, invoice):
        g = goal(ws, "overdue_reduction", 10_000, date(2026, 12, 1), date(2026, 12, 31))
        invoice(25_000, date(2026, 10, 1), due=date(2026, 11, 1))

        p = goals.compute_goal_progress(ws.id, g)

        assert p["is_achieved"] is False
        assert p["progress_percent"] == 0.0
        assert p["status"] == "behind"

    def test_collection_rate_in_basis_points(self, ws, invoice):
        g = goal(ws, "collection_rate", 9_000, date(2026, 11, 1), date(2026, 12, 31), "one_time")
        due = date(2026, 11, 20)
        invoice(200_000, date(2026, 11, 1), due=due, paid_on=due)  # on time
        invoice(100_000, date(2026, 11, 1), due=due, paid_on=due + timedelta(days=3))  # late

        p = goals.compute_goal_progress(ws.id, g)

        assert p["unit"] == "basis_points"
        assert p["current_value_paise"] == 6_667  # 2/3 on time
        assert p["is_achieved"] is False
        assert p["on_track"] is False
        assert p["progress_percent"] == round(6_667 * 100 / 9_000, 1)

    def test_collection_rate_with_nothing_due_is_no_data(self, ws):
        g = goal(ws, "collection_rate", 9_000, date(2026, 12, 1), date(2026, 12, 31))

        p = goals.compute_goal_progress(ws.id, g)

        assert p["has_data"] is False
        assert p["status"] == "no_data"
        assert p["on_track"] is True

    def test_new_clients_counted_by_first_invoice(self, ws, invoice):
        g = goal(ws, "new_clients", 300, date(2026, 12, 1), date(2026, 12, 31))
        invoice(1_000, date(2026, 10, 1), party="Old")
        invoice(1_000, date(2026, 12, 2), party="Old")  # not new
        invoice(1_000, date(2026, 12, 3), party="New 1")
        invoice(1_000, date(2026, 12, 4), party="New 2")

        p = goals.compute_goal_progress(ws.id, g)

        assert p["current_value_paise"] == 200
        assert p["unit"] == "count"

    def test_not_started(self, ws):
        g = goal(ws, "monthly_revenue", 1_000, date(2027, 1, 1), date(2027, 1, 31))
        p = goals.compute_goal_progress(ws.id, g)
        assert p["status"] == "not_started"
        assert p["current_value_paise"] == 0
        assert p["on_track"] is True


# --- API -----------------------------------------------------------------------------------

URL = "/api/goals/"
NEW_GOAL = {
    "goal_type": "monthly_revenue",
    "label": "Hit ₹5L in December",
    "target_value": "500000",
    "period": "monthly",
    "start_date": "2026-12-01",
    "end_date": "2026-12-31",
}


@pytest.fixture
def member_client(make_user, user):
    workspace = user.profile.workspace
    member = make_user(email="member@example.com", workspace_name="Member's own")
    WorkspaceMembership.objects.create(workspace=workspace, user=member, role="member")
    client = APIClient()
    client.force_login(member)
    assert (
        client.post(
            "/api/workspaces/switch/", {"workspace_id": str(workspace.id)}, format="json"
        ).status_code
        == 200
    )
    return client


class TestGoalApi:
    def test_create_converts_target(self, auth_client, ws):
        res = auth_client.post(URL, NEW_GOAL, format="json")

        assert res.status_code == 201, res.json()
        data = res.json()["data"]
        assert data["target_value_paise"] == 50_000_000
        assert data["target_value"] == "500000.00"
        assert "progress_percent" in data
        assert AuditLog.objects.filter(entity_type="financial_goal", action="created").exists()

    @pytest.mark.parametrize(
        ("goal_type", "value", "stored"),
        [
            ("collection_rate", "95", 9_500),
            ("collection_rate", "92.5", 9_250),
            ("new_clients", "3", 300),
        ],
    )
    def test_percent_and_count_targets(self, auth_client, goal_type, value, stored):
        res = auth_client.post(
            URL, {**NEW_GOAL, "goal_type": goal_type, "target_value": value}, format="json"
        )
        assert res.status_code == 201, res.json()
        assert res.json()["data"]["target_value_paise"] == stored

    @pytest.mark.parametrize(
        "changes",
        [
            {"end_date": "2026-12-01"},
            {"end_date": "2026-11-30"},
            {"goal_type": "bogus"},
            {"target_value": "0"},
            {"target_value": "-5"},
            {"goal_type": "collection_rate", "target_value": "101"},
            {"goal_type": "new_clients", "target_value": "2.5"},
            {"label": "   "},
        ],
    )
    def test_validation(self, auth_client, changes):
        assert auth_client.post(URL, {**NEW_GOAL, **changes}, format="json").status_code == 422

    def test_list_returns_progress_fields(self, auth_client, ws, invoice):
        auth_client.post(URL, NEW_GOAL, format="json")
        invoice(10_000_000, date(2026, 12, 2))

        data = auth_client.get(URL).json()["data"]

        assert len(data) == 1
        assert {
            "goal_id",
            "current_value_paise",
            "progress_percent",
            "is_achieved",
            "days_remaining",
            "on_track",
            "projected_value_paise",
        } <= set(data[0])
        assert data[0]["current_value_paise"] == 10_000_000
        assert data[0]["progress_percent"] == 20.0

    def test_patch_label_and_target_only(self, auth_client):
        goal_id = auth_client.post(URL, NEW_GOAL, format="json").json()["data"]["id"]

        ok = auth_client.patch(
            f"{URL}{goal_id}/", {"label": "New", "target_value": "600000"}, format="json"
        )
        locked = auth_client.patch(f"{URL}{goal_id}/", {"end_date": "2027-01-31"}, format="json")

        assert ok.status_code == 200
        assert ok.json()["data"]["label"] == "New"
        assert ok.json()["data"]["target_value_paise"] == 60_000_000
        assert locked.status_code == 422
        assert "end_date" in locked.json()["error"]["fields"]

    def test_delete_is_soft_and_audited(self, auth_client, ws):
        goal_id = auth_client.post(URL, NEW_GOAL, format="json").json()["data"]["id"]

        assert auth_client.delete(f"{URL}{goal_id}/").status_code == 204

        assert FinancialGoal.objects.get(pk=goal_id).is_active is False
        assert auth_client.get(URL).json()["data"] == []
        assert AuditLog.objects.filter(entity_type="financial_goal", action="deleted").exists()

    def test_member_can_read_but_not_write(self, member_client, auth_client):
        goal_id = auth_client.post(URL, NEW_GOAL, format="json").json()["data"]["id"]

        assert member_client.get(URL).status_code == 200
        assert member_client.post(URL, NEW_GOAL, format="json").status_code == 403
        assert (
            member_client.patch(f"{URL}{goal_id}/", {"label": "x"}, format="json").status_code
            == 403
        )
        assert member_client.delete(f"{URL}{goal_id}/").status_code == 403

    def test_other_workspace(self, auth_client, other_client):
        goal_id = auth_client.post(URL, NEW_GOAL, format="json").json()["data"]["id"]
        assert other_client.get(URL).json()["data"] == []
        assert other_client.delete(f"{URL}{goal_id}/").status_code == 403

    def test_dashboard_lists_goal_progress(self, auth_client):
        auth_client.post(URL, NEW_GOAL, format="json")
        data = auth_client.get("/api/dashboard/").json()["data"]
        assert [g["label"] for g in data["goals"]] == ["Hit ₹5L in December"]
