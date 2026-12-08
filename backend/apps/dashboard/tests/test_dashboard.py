"""Dashboard summary, financial activity chart, deadline alerts and recent payments."""

from datetime import date, datetime, timedelta
from unittest import mock
from zoneinfo import ZoneInfo

import pytest

from apps.dashboard.services import chart_range
from apps.invoices.models import Invoice
from apps.parties.models import Party

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 9)  # a Wednesday


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY) as patched:
        yield patched


def days(n: int) -> str:
    return str(TODAY + timedelta(days=n))


def pay(client, invoice_id, amount, on=None, confirm_over=False):
    response = client.post(
        f"/api/invoices/{invoice_id}/payments/",
        {
            "amount": amount,
            "payment_date": str(on or TODAY),
            "method": "upi",
            "is_overpayment_confirmed": confirm_over,
        },
        format="json",
    )
    assert response.status_code == 201, response.json()


def get(client, url):
    response = client.get(url)
    assert response.status_code == 200, response.json()
    return response.json()["data"]


@pytest.fixture
def supplier(user):
    return Party.objects.create(
        workspace=user.profile.workspace, type="supplier", display_name="Bharat Steel"
    )


ZERO_SUMMARY = {
    "receivables": {"total_invoiced": "0.00", "total_received": "0.00", "outstanding": "0.00"},
    "payables": {"total_invoiced": "0.00", "total_paid": "0.00", "outstanding": "0.00"},
    "overdue": {
        "incoming_count": 0,
        "incoming_amount": "0.00",
        "outgoing_count": 0,
        "outgoing_amount": "0.00",
    },
    "due_soon": {"incoming_count": 0, "outgoing_count": 0},
    "invoices_this_month": 0,
}


class TestSummary:
    URL = "/api/dashboard/summary/"

    def test_empty_workspace_is_all_zeros(self, auth_client):
        assert get(auth_client, self.URL) == ZERO_SUMMARY

    def test_receivables(self, auth_client, make_confirmed_invoice):
        a = make_confirmed_invoice(total="1000.00")
        b = make_confirmed_invoice(total="500.00")
        make_confirmed_invoice(total="250.00")
        pay(auth_client, a["id"], "400.00")
        pay(auth_client, b["id"], "500.00")
        rec = get(auth_client, self.URL)["receivables"]
        assert rec == {
            "total_invoiced": "1750.00",
            "total_received": "900.00",
            "outstanding": "850.00",  # 600 + 0 + 250
        }

    def test_payables(self, auth_client, make_confirmed_invoice, supplier):
        a = make_confirmed_invoice(total="800.00", direction="outgoing", party_obj=supplier)
        make_confirmed_invoice(total="200.00", direction="outgoing", party_obj=supplier)
        pay(auth_client, a["id"], "300.00")
        summary = get(auth_client, self.URL)
        assert summary["payables"] == {
            "total_invoiced": "1000.00",
            "total_paid": "300.00",
            "outstanding": "700.00",
        }
        assert summary["receivables"]["total_invoiced"] == "0.00"

    def test_overpayment_does_not_hide_other_outstanding(self, auth_client, make_confirmed_invoice):
        a = make_confirmed_invoice(total="100.00")
        make_confirmed_invoice(total="100.00")
        pay(auth_client, a["id"], "150.00", confirm_over=True)
        rec = get(auth_client, self.URL)["receivables"]
        # Per-invoice outstanding (0 + 100), not total minus received (200 - 150 = 50).
        assert rec == {
            "total_invoiced": "200.00",
            "total_received": "150.00",
            "outstanding": "100.00",
        }

    def test_overdue_and_due_soon(self, auth_client, make_confirmed_invoice, supplier):
        m = make_confirmed_invoice
        a = m(total="1000.00", due_date=days(-3))  # overdue incoming, part paid
        pay(auth_client, a["id"], "250.00")
        m(total="500.00", due_date=days(-1))  # overdue incoming
        b = m(total="300.00", due_date=days(-10))  # past due but paid: never overdue
        pay(auth_client, b["id"], "300.00")
        m(total="700.00", due_date=days(-2), direction="outgoing", party_obj=supplier)
        m(total="100.00", due_date=days(0))  # due today: due soon
        m(total="100.00", due_date=days(7))  # edge of the 7-day window: due soon
        m(total="100.00", due_date=days(8))  # not due yet
        m(total="100.00", due_date=days(2), direction="outgoing", party_obj=supplier)
        summary = get(auth_client, self.URL)
        assert summary["overdue"] == {
            "incoming_count": 2,
            "incoming_amount": "1250.00",  # 750 + 500 outstanding
            "outgoing_count": 1,
            "outgoing_amount": "700.00",
        }
        assert summary["due_soon"] == {"incoming_count": 2, "outgoing_count": 1}

    def test_today_comes_from_workspace_timezone(self, auth_client, user, frozen_today):
        workspace = user.profile.workspace
        workspace.timezone = "America/Los_Angeles"
        workspace.save()
        get(auth_client, self.URL)
        assert frozen_today.call_args.args[0] == "America/Los_Angeles"

    def test_pending_and_archived_excluded(self, auth_client, make_confirmed_invoice, upload):
        kept = make_confirmed_invoice(total="100.00", due_date=days(-1))
        archived = make_confirmed_invoice(total="900.00", due_date=days(-1))
        pay(auth_client, archived["id"], "50.00")
        auth_client.post(f"/api/invoices/{archived['id']}/archive/")
        pending = upload().json()["data"]["invoice_id"]
        auth_client.put(f"/api/invoices/{pending}/", {"total": "5000"}, format="json")

        summary = get(auth_client, self.URL)
        assert summary["receivables"] == {
            "total_invoiced": "100.00",
            "total_received": "0.00",
            "outstanding": "100.00",
        }
        assert summary["overdue"]["incoming_count"] == 1
        assert Invoice.objects.filter(pk=kept["id"]).exists()

    def test_invoices_this_month(self, auth_client, make_confirmed_invoice, user, upload):
        tz = ZoneInfo(user.profile.workspace.timezone)
        this_month = [make_confirmed_invoice()["id"] for _ in range(2)]
        last_month = make_confirmed_invoice()["id"]
        upload()  # pending: not counted
        Invoice.objects.filter(pk__in=this_month).update(
            created_at=datetime(2026, 12, 1, 0, 30, tzinfo=tz)  # just after midnight, IST
        )
        Invoice.objects.filter(pk=last_month).update(
            created_at=datetime(2026, 11, 30, 23, 30, tzinfo=tz)
        )
        assert get(auth_client, self.URL)["invoices_this_month"] == 2

    def test_workspace_isolation(self, auth_client, other_client, make_confirmed_invoice):
        inv = make_confirmed_invoice(total="1000.00", due_date=days(-1))
        pay(auth_client, inv["id"], "100.00")
        theirs = get(other_client, self.URL)
        assert theirs == {**ZERO_SUMMARY, "invoices_this_month": theirs["invoices_this_month"]}
        assert theirs["invoices_this_month"] == 0

    def test_unauthenticated(self, api_client):
        assert api_client.get(self.URL).status_code == 401


class TestChartRanges:
    def test_weekly_current_week_mon_to_sun(self):
        rng = chart_range("weekly", 0, TODAY)
        assert (rng.start, rng.end) == (date(2026, 12, 7), date(2026, 12, 13))
        assert rng.labels == ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
        assert rng.period_label == "7–13 Dec 2026"

    def test_weekly_offsets_and_labels_across_months_and_years(self):
        assert chart_range("weekly", -1, TODAY).start == date(2026, 11, 30)
        assert chart_range("weekly", -1, TODAY).period_label == "30 Nov – 6 Dec 2026"
        assert chart_range("weekly", 3, TODAY).period_label == "28 Dec 2026 – 3 Jan 2027"
        sunday = date(2026, 12, 13)
        assert chart_range("weekly", 0, sunday).start == date(2026, 12, 7)  # Sunday ends the week

    @pytest.mark.parametrize(
        ("period", "days_in_month", "label"),
        [(0, 31, "Dec 2026"), (-1, 30, "Nov 2026"), (-10, 28, "Feb 2026"), (-34, 29, "Feb 2024")],
    )
    def test_monthly_days_in_month(self, period, days_in_month, label):
        rng = chart_range("monthly", period, TODAY)
        assert len(rng.labels) == days_in_month
        assert rng.labels[0] == "1" and rng.labels[-1] == str(days_in_month)
        assert rng.period_label == label

    def test_monthly_crosses_year_boundary(self):
        assert chart_range("monthly", 1, TODAY).period_label == "Jan 2027"

    def test_yearly(self):
        rng = chart_range("yearly", -1, TODAY)
        assert len(rng.labels) == 12 and rng.labels[0] == "Jan" and rng.labels[-1] == "Dec"
        assert (rng.start, rng.end, rng.period_label) == (
            date(2025, 1, 1),
            date(2025, 12, 31),
            "2025",
        )


class TestChartEndpoint:
    URL = "/api/dashboard/chart/"

    def test_weekly_zero_filled(self, auth_client):
        body = get(auth_client, f"{self.URL}?view=weekly&period=0")
        assert body["view"] == "weekly" and body["period"] == 0
        assert body["income"] == ["0.00"] * 7 and body["expense"] == ["0.00"] * 7
        assert (body["start_date"], body["end_date"]) == ("2026-12-07", "2026-12-13")

    def test_payments_land_in_the_right_buckets(
        self, auth_client, make_confirmed_invoice, supplier
    ):
        sale = make_confirmed_invoice(total="10000.00")
        bill = make_confirmed_invoice(total="10000.00", direction="outgoing", party_obj=supplier)
        pay(auth_client, sale["id"], "1500.00", on=date(2026, 12, 8))  # Tue
        pay(auth_client, sale["id"], "500.00", on=date(2026, 12, 8))  # same day: summed
        pay(auth_client, bill["id"], "750.00", on=date(2026, 12, 13))  # Sun
        pay(auth_client, sale["id"], "100.00", on=date(2026, 12, 6))  # previous week

        week = get(auth_client, f"{self.URL}?view=weekly")
        assert week["income"] == ["0.00", "2000.00", "0.00", "0.00", "0.00", "0.00", "0.00"]
        assert week["expense"] == ["0.00"] * 6 + ["750.00"]

        prev = get(auth_client, f"{self.URL}?view=weekly&period=-1")
        assert prev["income"][-1] == "100.00"  # Sun 6 Dec

        month = get(auth_client, f"{self.URL}?view=monthly")
        assert len(month["income"]) == 31
        assert month["income"][7] == "2000.00" and month["income"][5] == "100.00"
        assert month["expense"][12] == "750.00"

        year = get(auth_client, f"{self.URL}?view=yearly")
        assert year["income"][11] == "2100.00" and year["expense"][11] == "750.00"
        assert year["income"][:11] == ["0.00"] * 11

    def test_payments_on_archived_invoices_still_count_but_pending_never(
        self, auth_client, make_confirmed_invoice
    ):
        inv = make_confirmed_invoice(total="100.00")
        pay(auth_client, inv["id"], "100.00")
        auth_client.post(f"/api/invoices/{inv['id']}/archive/")
        body = get(auth_client, f"{self.URL}?view=weekly")
        assert body["income"][2] == "100.00"  # Wed: money really moved

    def test_monthly_view_february(self, auth_client):
        body = get(auth_client, f"{self.URL}?view=monthly&period=-10")
        assert body["period_label"] == "Feb 2026" and len(body["labels"]) == 28

    def test_future_period_allowed(self, auth_client):
        assert get(auth_client, f"{self.URL}?view=monthly&period=1")["period_label"] == "Jan 2027"

    @pytest.mark.parametrize(
        "query",
        [
            "?view=daily",
            "?view=weekly&period=abc",
            "?view=weekly&period=1.5",
            "?view=yearly&period=99999",
        ],
    )
    def test_invalid_params(self, auth_client, query):
        assert auth_client.get(self.URL + query).status_code == 422

    def test_workspace_isolation(self, auth_client, other_client, make_confirmed_invoice):
        inv = make_confirmed_invoice(total="100.00")
        pay(auth_client, inv["id"], "100.00")
        assert get(other_client, f"{self.URL}?view=weekly")["income"] == ["0.00"] * 7


class TestAlerts:
    URL = "/api/invoices/alerts/"

    def test_overdue_and_due_soon_most_urgent_first(
        self, auth_client, make_confirmed_invoice, supplier, party
    ):
        m = make_confirmed_invoice
        due_soon = m(invoice_number="SOON", total="400.00", due_date=days(5))
        overdue = m(invoice_number="LATE", total="1000.00", due_date=days(-3))
        pay(auth_client, overdue["id"], "250.00")
        m(
            invoice_number="BILL",
            total="200.00",
            due_date=days(-1),
            direction="outgoing",
            party_obj=supplier,
        )
        m(invoice_number="LATER", total="100.00", due_date=days(30))  # not due: excluded
        m(invoice_number="NODATE", total="100.00")  # no due date: excluded

        alerts = get(auth_client, self.URL)
        assert [a["invoice_number"] for a in alerts] == ["LATE", "BILL", "SOON"]
        late = alerts[0]
        assert late == {
            "id": overdue["id"],
            "invoice_number": "LATE",
            "party": {"id": str(party.id), "display_name": "Sharma Textiles"},
            "direction": "incoming",
            "due_date": days(-3),
            "total": "1000.00",
            "outstanding": "750.00",
            "payment_status": "partially_paid",
            "timing_status": "overdue",
            "days_overdue": 3,
            "days_until_due": None,
        }
        soon = alerts[2]
        assert (soon["id"], soon["timing_status"]) == (due_soon["id"], "due_soon")
        assert (soon["days_overdue"], soon["days_until_due"]) == (None, 5)

    def test_due_today_is_due_soon_with_zero_days(self, auth_client, make_confirmed_invoice):
        make_confirmed_invoice(due_date=days(0))
        alert = get(auth_client, self.URL)[0]
        assert (alert["timing_status"], alert["days_until_due"]) == ("due_soon", 0)

    def test_paid_invoices_never_appear(self, auth_client, make_confirmed_invoice):
        paid = make_confirmed_invoice(total="100.00", due_date=days(-5))
        pay(auth_client, paid["id"], "100.00")
        over = make_confirmed_invoice(total="100.00", due_date=days(-5))
        pay(auth_client, over["id"], "150.00", confirm_over=True)
        assert get(auth_client, self.URL) == []

    def test_archived_and_pending_excluded(self, auth_client, make_confirmed_invoice, upload):
        inv = make_confirmed_invoice(due_date=days(-5))
        auth_client.post(f"/api/invoices/{inv['id']}/archive/")
        pending = upload().json()["data"]["invoice_id"]
        auth_client.put(
            f"/api/invoices/{pending}/", {"total": "10", "due_date": days(-5)}, format="json"
        )
        assert get(auth_client, self.URL) == []

    def test_limited_to_20(self, auth_client, make_confirmed_invoice):
        for n in range(22):
            make_confirmed_invoice(invoice_number=f"N{n:02}", due_date=days(-30 + n))
        alerts = get(auth_client, self.URL)
        assert len(alerts) == 20
        assert alerts[0]["invoice_number"] == "N00"  # most overdue first

    def test_workspace_isolation(self, auth_client, other_client, make_confirmed_invoice):
        make_confirmed_invoice(due_date=days(-1))
        assert get(other_client, self.URL) == []

    def test_alerts_route_is_not_an_invoice_id(self, auth_client):
        assert auth_client.get(self.URL).status_code == 200


class TestRecentPayments:
    URL = "/api/payments/"

    def test_latest_first_with_context(self, auth_client, make_confirmed_invoice, party):
        inv = make_confirmed_invoice(invoice_number="INV-1", total="1000.00")
        for amount in ("10.00", "20.00", "30.00"):
            pay(auth_client, inv["id"], amount)
        rows = get(auth_client, self.URL + "?page_size=2")
        assert [r["amount"] for r in rows] == ["30.00", "20.00"]
        assert rows[0]["invoice"] == {
            "id": inv["id"],
            "invoice_number": "INV-1",
            "direction": "incoming",
        }
        assert rows[0]["party"] == {"id": str(party.id), "display_name": "Sharma Textiles"}
        assert rows[0]["method"] == "upi"

    def test_ordered_by_payment_date_not_entry_time(self, auth_client, make_confirmed_invoice):
        inv = make_confirmed_invoice(total="1000.00")
        pay(auth_client, inv["id"], "1.00", on=TODAY - timedelta(days=1))
        pay(auth_client, inv["id"], "2.00", on=TODAY - timedelta(days=9))  # recorded last, older
        pay(auth_client, inv["id"], "3.00", on=TODAY)
        rows = get(auth_client, self.URL)
        assert [r["amount"] for r in rows] == ["3.00", "1.00", "2.00"]

    def test_scoped_and_validated(self, auth_client, other_client, make_confirmed_invoice):
        inv = make_confirmed_invoice()
        pay(auth_client, inv["id"], "10.00")
        assert get(other_client, self.URL) == []
        assert auth_client.get(self.URL + "?page_size=0").status_code == 422
        assert auth_client.get(self.URL + "?page_size=x").status_code == 422
