"""Phase 17B: services/cashflow.py and the forecast / opening balance / recurring item APIs."""

from datetime import date, timedelta
from unittest import mock

import pytest
from rest_framework.test import APIClient

from apps.invoices.models import Invoice
from apps.parties.models import Party
from apps.payments.models import Payment
from apps.workspaces.models import AuditLog, RecurringCashItem, WorkspaceMembership
from services import cashflow

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 11)
TOMORROW = TODAY + timedelta(days=1)
OPENING = 1_000_000  # ₹10,000.00


@pytest.fixture(autouse=True)
def frozen_today():
    with (
        mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY),
        mock.patch("apps.workspaces.views.today_in_tz", return_value=TODAY),
    ):
        yield


@pytest.fixture
def ws(user):
    workspace = user.profile.workspace
    workspace.opening_cash_balance_paise = OPENING
    workspace.opening_cash_balance_updated_at = TODAY
    workspace.save()
    return workspace


@pytest.fixture
def customer(ws):
    return Party.objects.create(workspace=ws, type="customer", display_name="Acme")


@pytest.fixture
def supplier(ws):
    return Party.objects.create(workspace=ws, type="supplier", display_name="Vendor")


@pytest.fixture
def invoice(ws, user, customer, supplier):
    counter = iter(range(1, 10_000))

    def _make(total, due_in=None, direction="incoming", **fields):
        return Invoice.objects.create(
            workspace=ws,
            party=customer if direction == "incoming" else supplier,
            direction=direction,
            invoice_number=f"{'INV' if direction == 'incoming' else 'BILL'}-{next(counter):03d}",
            invoice_date=TODAY - timedelta(days=5),
            due_date=None if due_in is None else TODAY + timedelta(days=due_in),
            total_paise=total,
            review_status=fields.pop("review_status", "confirmed"),
            created_by=user,
            **fields,
        )

    return _make


def pay(invoice, amount, on):
    return Payment.objects.create(
        workspace=invoice.workspace,
        invoice=invoice,
        amount_paise=amount,
        payment_date=on,
        method="upi",
    )


def item(ws, **fields):
    defaults = {"label": "Rent", "amount_paise": 50_000, "direction": "out", "frequency": "monthly"}
    return RecurringCashItem.objects.create(workspace=ws, **{**defaults, **fields})


def day_of(result, n: int) -> dict:
    """The forecast entry for TODAY + n days (n = 1 is tomorrow, the first day)."""
    entry = result["forecast_days"][n - 1]
    assert entry["date"] == (TODAY + timedelta(days=n)).isoformat()
    return entry


def fired_on(result) -> list[date]:
    return [
        date.fromisoformat(d["date"])
        for d in result["forecast_days"]
        if d["inflow_items"] or d["outflow_items"]
    ]


# --- engine ---------------------------------------------------------------------------------


class TestForecast:
    def test_no_invoices_flat_at_opening_balance(self, ws):
        result = cashflow.forecast_90_days(ws.id)

        days = result["forecast_days"]
        assert len(days) == 90
        assert days[0]["date"] == TOMORROW.isoformat()
        assert days[-1]["date"] == (TODAY + timedelta(days=90)).isoformat()
        assert all(d["inflows_paise"] == d["outflows_paise"] == 0 for d in days)
        assert all(d["balance_paise"] == OPENING for d in days)
        assert result["current_balance_paise"] == OPENING
        assert result["summary"] == {
            "total_projected_inflows_paise": 0,
            "total_projected_outflows_paise": 0,
            "minimum_balance_paise": OPENING,
            "minimum_balance_date": TOMORROW.isoformat(),
            "cash_positive_throughout": True,
        }

    def test_sent_invoice_raises_balance_on_due_day(self, ws, invoice):
        inv = invoice(200_000, due_in=15)
        result = cashflow.forecast_90_days(ws.id)

        assert day_of(result, 14)["balance_paise"] == OPENING
        day = day_of(result, 15)
        assert day["inflows_paise"] == 200_000
        assert day["balance_paise"] == OPENING + 200_000
        assert day["inflow_items"] == [
            {
                "type": "invoice",
                "invoice_id": str(inv.id),
                "reference": "INV-001",
                "party_name": "Acme",
                "amount_paise": 200_000,
                "due_date": (TODAY + timedelta(days=15)).isoformat(),
                "delayed": False,
            }
        ]
        assert day_of(result, 90)["balance_paise"] == OPENING + 200_000

    def test_received_invoice_lowers_balance_on_due_day(self, ws, invoice):
        invoice(300_000, due_in=10, direction="outgoing")
        result = cashflow.forecast_90_days(ws.id)

        assert day_of(result, 9)["balance_paise"] == OPENING
        assert day_of(result, 10)["outflows_paise"] == 300_000
        assert day_of(result, 10)["net_paise"] == -300_000
        assert day_of(result, 10)["balance_paise"] == OPENING - 300_000
        assert day_of(result, 10)["outflow_items"][0]["reference"] == "BILL-001"

    def test_only_outstanding_amounts_of_unpaid_invoices(self, ws, invoice):
        partial = invoice(100_000, due_in=5)
        pay(partial, 40_000, on=TODAY - timedelta(days=1))  # before the opening date
        paid = invoice(50_000, due_in=6)
        pay(paid, 50_000, on=TODAY - timedelta(days=1))
        invoice(70_000, due_in=-3)  # overdue: no date to project it on
        invoice(80_000, due_in=0)  # due today: before the forecast starts
        invoice(90_000)  # no due date
        invoice(11_000, due_in=91)  # beyond the window
        invoice(12_000, due_in=8, review_status="pending_review")
        invoice(13_000, due_in=8, is_archived=True)
        invoice(14_000, due_in=8, currency="USD")

        result = cashflow.forecast_90_days(ws.id)
        assert result["summary"]["total_projected_inflows_paise"] == 60_000
        assert fired_on(result) == [TODAY + timedelta(days=5)]

    def test_payments_since_opening_date_bring_balance_current(self, ws, invoice):
        ws.opening_cash_balance_updated_at = TODAY - timedelta(days=10)
        ws.save()
        sale = invoice(500_000)
        bill = invoice(200_000, direction="outgoing")
        pay(sale, 300_000, on=TODAY - timedelta(days=4))
        pay(bill, 120_000, on=TODAY)
        pay(sale, 99_000, on=TODAY - timedelta(days=10))  # on the opening date: included in it

        result = cashflow.forecast_90_days(ws.id)
        assert result["received_since_opening_paise"] == 300_000
        assert result["paid_since_opening_paise"] == 120_000
        assert result["current_balance_paise"] == OPENING + 300_000 - 120_000
        assert day_of(result, 1)["balance_paise"] == OPENING + 180_000

    def test_minimum_balance_identified(self, ws, invoice):
        invoice(1_500_000, due_in=10, direction="outgoing")
        invoice(400_000, due_in=30, direction="outgoing")
        invoice(3_000_000, due_in=20)
        invoice(2_000_000, due_in=40, direction="outgoing")

        summary = cashflow.forecast_90_days(ws.id)["summary"]
        # day 10: 10,000 - 15,000 = -5,000 (lowest); day 40: 10,000 - 15,000 + 30,000 - 4,000
        # - 20,000 = 1,000
        assert summary["minimum_balance_paise"] == OPENING - 1_500_000
        assert summary["minimum_balance_date"] == (TODAY + timedelta(days=10)).isoformat()
        assert summary["cash_positive_throughout"] is False
        assert summary["total_projected_inflows_paise"] == 3_000_000
        assert summary["total_projected_outflows_paise"] == 3_900_000

    def test_opening_balance_required(self, user):
        with pytest.raises(cashflow.OpeningBalanceRequired):
            cashflow.forecast_90_days(user.profile.workspace.id)

    def test_other_workspace_invoices_are_ignored(self, ws, other_user):
        other_ws = other_user.profile.workspace
        party = Party.objects.create(workspace=other_ws, type="customer", display_name="X")
        Invoice.objects.create(
            workspace=other_ws,
            party=party,
            direction="incoming",
            due_date=TODAY + timedelta(days=3),
            total_paise=5_000,
            review_status="confirmed",
            created_by=other_user,
        )
        assert cashflow.forecast_90_days(ws.id)["summary"]["total_projected_inflows_paise"] == 0


class TestRecurringItems:
    def test_monthly_fires_on_its_day_each_month(self, ws):
        rent = item(ws, day_of_month=5, amount_paise=50_000)
        result = cashflow.forecast_90_days(ws.id)

        # Window: 12 Dec 2026 – 11 Mar 2027. 5 Dec is before it.
        assert fired_on(result) == [date(2027, 1, 5), date(2027, 2, 5), date(2027, 3, 5)]
        assert day_of(result, 25)["outflow_items"] == [
            {
                "type": "recurring",
                "recurring_item_id": str(rent.id),
                "label": "Rent",
                "amount_paise": 50_000,
            }
        ]
        assert result["summary"]["total_projected_outflows_paise"] == 150_000
        assert day_of(result, 90)["balance_paise"] == OPENING - 150_000

    def test_weekly_fires_every_7_days_from_tomorrow(self, ws):
        item(ws, frequency="weekly", day_of_month=None, direction="in", amount_paise=1_000)
        dates = fired_on(cashflow.forecast_90_days(ws.id))
        assert dates[0] == TOMORROW
        assert len(dates) == 13  # days 1, 8, …, 85
        assert all((b - a).days == 7 for a, b in zip(dates, dates[1:], strict=False))

    def test_weekly_starts_on_next_day_of_month(self, ws):
        item(ws, frequency="weekly", day_of_month=20)
        dates = fired_on(cashflow.forecast_90_days(ws.id))
        assert dates[:3] == [date(2026, 12, 20), date(2026, 12, 27), date(2027, 1, 3)]

    def test_weekly_day_already_passed_this_month_starts_next_month(self, ws):
        item(ws, frequency="weekly", day_of_month=3)
        assert fired_on(cashflow.forecast_90_days(ws.id))[0] == date(2027, 1, 3)

    def test_quarterly_fires_in_gst_quarter_months(self, ws):
        item(ws, frequency="quarterly", day_of_month=15)
        # Jan is the only quarter month (Jan/Apr/Jul/Oct) in 12 Dec – 11 Mar.
        assert fired_on(cashflow.forecast_90_days(ws.id)) == [date(2027, 1, 15)]

    def test_day_after_28_uses_last_day_of_short_months(self, ws):
        item(ws, day_of_month=31)
        assert fired_on(cashflow.forecast_90_days(ws.id)) == [
            date(2026, 12, 31),
            date(2027, 1, 31),
            date(2027, 2, 28),
        ]

    def test_occurrences_day_30_in_leap_february(self):
        rent = RecurringCashItem(frequency="monthly", day_of_month=30)
        assert cashflow.occurrences(rent, date(2028, 2, 1), date(2028, 3, 31)) == [
            date(2028, 2, 29),
            date(2028, 3, 30),
        ]

    def test_inactive_items_are_ignored(self, ws):
        item(ws, day_of_month=5, is_active=False)
        assert fired_on(cashflow.forecast_90_days(ws.id)) == []

    def test_recurring_and_invoice_on_same_day_combine(self, ws, invoice):
        item(ws, day_of_month=26, amount_paise=10_000)
        invoice(25_000, due_in=15)  # 26 Dec
        day = day_of(cashflow.forecast_90_days(ws.id), 15)
        assert (day["inflows_paise"], day["outflows_paise"], day["net_paise"]) == (
            25_000,
            10_000,
            15_000,
        )


class TestScenario:
    def test_delay_moves_invoice_later(self, ws, invoice):
        inv = invoice(200_000, due_in=15)
        base = cashflow.forecast_90_days(ws.id)
        result = cashflow.forecast_scenario(ws.id, 10, [inv.id])

        for n in range(1, 25):  # days 15–24 no longer include the payment
            assert day_of(result, n)["balance_paise"] == OPENING
        assert day_of(base, 15)["balance_paise"] == OPENING + 200_000
        day25 = day_of(result, 25)
        assert day25["inflows_paise"] == 200_000
        assert day25["inflow_items"][0]["delayed"] is True
        assert result["scenario"] == {"delay_days": 10, "invoice_ids": [str(inv.id)]}

    def test_only_listed_invoices_move(self, ws, invoice):
        moved = invoice(1_000, due_in=5)
        invoice(2_000, due_in=5)
        result = cashflow.forecast_scenario(ws.id, 3, [str(moved.id)])
        assert day_of(result, 5)["inflows_paise"] == 2_000
        assert day_of(result, 8)["inflows_paise"] == 1_000

    def test_overdue_invoice_delayed_into_window(self, ws, invoice):
        late = invoice(7_000, due_in=-2)
        result = cashflow.forecast_scenario(ws.id, 5, [late.id])
        assert day_of(result, 3)["inflows_paise"] == 7_000

    def test_delay_past_window_drops_invoice(self, ws, invoice):
        inv = invoice(7_000, due_in=85)
        result = cashflow.forecast_scenario(ws.id, 10, [inv.id])
        assert result["summary"]["total_projected_inflows_paise"] == 0


# --- API --------------------------------------------------------------------------------------

FORECAST = "/api/reports/cash-forecast/"
SCENARIO = "/api/reports/cash-forecast/scenario/"
BALANCE = "/api/workspace/opening-balance/"
ITEMS = "/api/workspace/recurring-items/"


@pytest.fixture
def member_client(make_user, user):
    workspace = user.profile.workspace
    member = make_user(email="member@example.com", workspace_name="Member's own")
    WorkspaceMembership.objects.create(workspace=workspace, user=member, role="member")
    client = APIClient()
    client.force_login(member)
    response = client.post(
        "/api/workspaces/switch/", {"workspace_id": str(workspace.id)}, format="json"
    )
    assert response.status_code == 200
    return client


class TestForecastApi:
    def test_opening_balance_not_set_is_400(self, auth_client):
        response = auth_client.get(FORECAST)
        assert response.status_code == 400
        assert response.json()["error"] == {
            "message": "Please set your opening cash balance to enable forecasting.",
            "code": "opening_balance_required",
        }

    def test_opening_balance_set_returns_90_days(self, auth_client, ws):
        response = auth_client.get(FORECAST)
        assert response.status_code == 200
        data = response.json()["data"]
        assert len(data["forecast_days"]) == 90
        assert data["opening_balance_date"] == TODAY.isoformat()

    def test_scenario_shifts_invoice(self, auth_client, ws, invoice):
        inv = invoice(200_000, due_in=15)
        response = auth_client.post(
            SCENARIO, {"delay_days": 10, "invoice_ids": [str(inv.id)]}, format="json"
        )
        assert response.status_code == 200, response.json()
        days = response.json()["data"]["forecast_days"]
        assert [d["balance_paise"] for d in days[14:24]] == [OPENING] * 10
        assert days[24]["balance_paise"] == OPENING + 200_000

    @pytest.mark.parametrize(
        "body",
        [
            {"delay_days": 0, "invoice_ids": ["00000000-0000-0000-0000-000000000001"]},
            {"delay_days": 91, "invoice_ids": ["00000000-0000-0000-0000-000000000001"]},
            {"delay_days": 5, "invoice_ids": []},
            {"delay_days": 5, "invoice_ids": ["not-a-uuid"]},
            {"delay_days": 5},
        ],
    )
    def test_scenario_validation(self, auth_client, ws, body):
        assert auth_client.post(SCENARIO, body, format="json").status_code == 422

    def test_scenario_max_20_invoices(self, auth_client, ws, invoice):
        ids = [str(invoice(1_000, due_in=5).id) for _ in range(21)]
        response = auth_client.post(SCENARIO, {"delay_days": 5, "invoice_ids": ids}, format="json")
        assert response.status_code == 422
        response = auth_client.post(
            SCENARIO, {"delay_days": 5, "invoice_ids": ids[:20]}, format="json"
        )
        assert response.status_code == 200

    def test_scenario_unknown_invoice_is_422(self, auth_client, ws):
        body = {"delay_days": 5, "invoice_ids": ["00000000-0000-0000-0000-000000000001"]}
        assert auth_client.post(SCENARIO, body, format="json").status_code == 422

    def test_scenario_other_workspace_invoice_is_403(self, auth_client, ws, other_user):
        other_ws = other_user.profile.workspace
        party = Party.objects.create(workspace=other_ws, type="customer", display_name="X")
        theirs = Invoice.objects.create(
            workspace=other_ws,
            party=party,
            direction="incoming",
            total_paise=5_000,
            review_status="confirmed",
            created_by=other_user,
        )
        body = {"delay_days": 5, "invoice_ids": [str(theirs.id)]}
        assert auth_client.post(SCENARIO, body, format="json").status_code == 403

    def test_member_can_read_forecast_and_run_scenario(self, member_client, ws, invoice):
        inv = invoice(1_000, due_in=5)
        assert member_client.get(FORECAST).status_code == 200
        body = {"delay_days": 5, "invoice_ids": [str(inv.id)]}
        assert member_client.post(SCENARIO, body, format="json").status_code == 200


class TestOpeningBalanceApi:
    def test_get_when_unset(self, auth_client):
        data = auth_client.get(BALANCE).json()["data"]
        assert data == {"balance_paise": 0, "balance": "0.00", "updated_at": None}

    def test_set_balance_defaults_to_today_and_is_audited(self, auth_client, user):
        response = auth_client.post(BALANCE, {"balance": "150000.00"}, format="json")
        assert response.status_code == 200, response.json()
        assert response.json()["data"] == {
            "balance_paise": 15_000_000,
            "balance": "150000.00",
            "updated_at": TODAY.isoformat(),
        }
        workspace = user.profile.workspace
        workspace.refresh_from_db()
        assert workspace.opening_cash_balance_paise == 15_000_000
        entry = AuditLog.objects.get(workspace=workspace, action="opening_balance_updated")
        assert entry.changes["balance_paise"] == {"before": 0, "after": 15_000_000}

    def test_negative_balance_and_past_date(self, auth_client):
        response = auth_client.post(
            BALANCE, {"balance": "-2500.50", "as_of_date": "2026-11-30"}, format="json"
        )
        assert response.status_code == 200
        assert response.json()["data"]["balance_paise"] == -250_050
        assert response.json()["data"]["updated_at"] == "2026-11-30"

    @pytest.mark.parametrize(
        "body",
        [
            {},
            {"balance": "abc"},
            {"balance": 1.5},
            {"balance": "100", "as_of_date": "2099-01-01"},
            {"balance": "100", "as_of_date": "31-12-2026"},
        ],
    )
    def test_validation(self, auth_client, body):
        assert auth_client.post(BALANCE, body, format="json").status_code == 422

    def test_member_cannot_set(self, member_client):
        assert member_client.get(BALANCE).status_code == 200
        assert member_client.post(BALANCE, {"balance": "1"}, format="json").status_code == 403


class TestRecurringItemsApi:
    BODY = {
        "label": "  Office   Rent ",
        "amount": "25000.00",
        "direction": "out",
        "frequency": "monthly",
        "day_of_month": 5,
    }

    def test_create_list_update_delete(self, auth_client, ws):
        response = auth_client.post(ITEMS, self.BODY, format="json")
        assert response.status_code == 201, response.json()
        created = response.json()["data"]
        assert created["label"] == "Office Rent"
        assert created["amount"] == "25000.00"
        assert created["amount_paise"] == 2_500_000

        listed = auth_client.get(ITEMS).json()["data"]
        assert [i["id"] for i in listed] == [created["id"]]

        url = f"{ITEMS}{created['id']}/"
        response = auth_client.patch(url, {"amount": "30000", "is_active": False}, format="json")
        assert response.status_code == 200, response.json()
        assert response.json()["data"]["amount_paise"] == 3_000_000
        assert auth_client.get(ITEMS).json()["data"] == []  # inactive hidden by default
        assert len(auth_client.get(f"{ITEMS}?include_inactive=true").json()["data"]) == 1

        assert auth_client.delete(url).status_code == 204
        assert not RecurringCashItem.objects.exists()
        actions = list(
            AuditLog.objects.filter(entity_type="recurring_cash_item")
            .order_by("created_at")
            .values_list("action", flat=True)
        )
        assert actions == ["created", "updated", "deleted"]

    @pytest.mark.parametrize(
        "change",
        [
            {"amount": "0"},
            {"amount": "-5"},
            {"direction": "sideways"},
            {"frequency": "daily"},
            {"day_of_month": 29},
            {"day_of_month": 0},
            {"day_of_month": None},  # required for monthly
            {"label": "   "},
        ],
    )
    def test_validation(self, auth_client, ws, change):
        response = auth_client.post(ITEMS, {**self.BODY, **change}, format="json")
        assert response.status_code == 422, response.json()

    def test_weekly_needs_no_day(self, auth_client, ws):
        body = {**self.BODY, "frequency": "weekly"}
        body.pop("day_of_month")
        assert auth_client.post(ITEMS, body, format="json").status_code == 201

    def test_patch_to_monthly_requires_day(self, auth_client, ws):
        body = {**self.BODY, "frequency": "weekly", "day_of_month": None}
        created = auth_client.post(ITEMS, body, format="json").json()["data"]
        response = auth_client.patch(
            f"{ITEMS}{created['id']}/", {"frequency": "quarterly"}, format="json"
        )
        assert response.status_code == 422

    def test_other_workspace_item_is_403(self, auth_client, other_user):
        theirs = item(other_user.profile.workspace, day_of_month=1)
        assert (
            auth_client.patch(f"{ITEMS}{theirs.id}/", {"label": "x"}, format="json").status_code
            == 403
        )
        assert auth_client.delete(f"{ITEMS}{theirs.id}/").status_code == 403

    def test_member_read_only(self, member_client, ws):
        assert member_client.get(ITEMS).status_code == 200
        assert member_client.post(ITEMS, self.BODY, format="json").status_code == 403
