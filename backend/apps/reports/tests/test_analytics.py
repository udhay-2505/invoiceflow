"""Phase 17A: services/analytics.py, the report endpoints and their CSV/PDF exports."""

from datetime import UTC, date, datetime, timedelta
from unittest import mock

import pytest

from apps.estimates.models import Estimate
from apps.invoices.models import Invoice, InvoiceLineItem
from apps.parties.models import Party
from apps.payments.models import Payment
from services import analytics

pytestmark = pytest.mark.django_db

TODAY = date(2026, 12, 11)  # a Friday; FY 2026-27, GST quarter Oct–Dec
FY = (date(2026, 4, 1), date(2027, 3, 31))


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY) as patched:
        yield patched


@pytest.fixture
def ws(user):
    return user.profile.workspace


@pytest.fixture
def customer(ws):
    return Party.objects.create(workspace=ws, type="customer", display_name="Sharma Textiles")


@pytest.fixture
def supplier(ws):
    return Party.objects.create(workspace=ws, type="supplier", display_name="Bharat Steel")


@pytest.fixture
def make_invoice(ws, user, customer):
    counter = iter(range(1, 10_000))

    def _make(
        total=100_000,
        direction="incoming",
        invoice_date=TODAY,
        due_date=None,
        party=None,
        **fields,
    ):
        return Invoice.objects.create(
            workspace=fields.pop("workspace", ws),
            party=party or customer,
            direction=direction,
            invoice_number=f"INV-{next(counter):04d}",
            invoice_date=invoice_date,
            due_date=due_date,
            total_paise=total,
            review_status=fields.pop("review_status", "confirmed"),
            created_by=fields.pop("created_by", user),
            **fields,
        )

    return _make


@pytest.fixture
def pay(user):
    def _pay(invoice, amount, on=TODAY):
        return Payment.objects.create(
            workspace=invoice.workspace,
            invoice=invoice,
            amount_paise=amount,
            payment_date=on,
            method="upi",
            created_by=user,
        )

    return _pay


def line(invoice, rate_bps, taxable, tax):
    return InvoiceLineItem.objects.create(
        workspace=invoice.workspace,
        invoice=invoice,
        description="Item",
        quantity=1,
        unit_price_paise=taxable,
        tax_rate_bps=rate_bps,
        subtotal_paise=taxable,
        tax_amount_paise=tax,
        line_total_paise=taxable + tax,
    )


def days_ago(n: int) -> date:
    return TODAY - timedelta(days=n)


# --- fiscal year helpers ---------------------------------------------------------------


class TestFiscalYear:
    def test_march_31_belongs_to_previous_year(self):
        assert analytics.current_fiscal_year(date(2026, 3, 31)) == (
            date(2025, 4, 1),
            date(2026, 3, 31),
        )

    def test_april_1_starts_new_year(self):
        assert analytics.current_fiscal_year(date(2026, 4, 1)) == (
            date(2026, 4, 1),
            date(2027, 3, 31),
        )

    def test_january_is_in_the_fy_that_started_last_april(self):
        assert analytics.current_fiscal_year(date(2027, 1, 15)) == FY

    def test_fiscal_year_for(self):
        assert analytics.fiscal_year_for(2026) == FY

    @pytest.mark.parametrize(
        ("as_of", "quarter"),
        [
            (date(2026, 4, 1), (date(2026, 4, 1), date(2026, 6, 30))),
            (date(2026, 9, 30), (date(2026, 7, 1), date(2026, 9, 30))),
            (date(2026, 12, 11), (date(2026, 10, 1), date(2026, 12, 31))),
            (date(2027, 2, 28), (date(2027, 1, 1), date(2027, 3, 31))),
        ],
    )
    def test_gst_quarters(self, as_of, quarter):
        assert analytics.gst_quarter(as_of) == quarter

    def test_previous_gst_quarter_crosses_year(self):
        assert analytics.previous_gst_quarter(date(2027, 1, 5)) == (
            date(2026, 10, 1),
            date(2026, 12, 31),
        )


# --- revenue / cost --------------------------------------------------------------------


class TestRevenueSummary:
    def test_totals_collected_outstanding(self, ws, make_invoice, pay):
        a = make_invoice(100_000, due_date=days_ago(5))  # partly paid, overdue
        b = make_invoice(50_000)  # fully paid
        make_invoice(25_000)  # unpaid, no due date
        pay(a, 40_000)
        pay(b, 50_000)

        result = analytics.revenue_summary(ws.id, *FY)

        assert result == {
            "total_paise": 175_000,
            "collected_paise": 90_000,
            "outstanding_paise": 85_000,
            "invoice_count": 3,
            "paid_count": 1,
            "overdue_count": 1,
        }

    def test_date_range_is_inclusive_and_uses_invoice_date(self, ws, make_invoice):
        make_invoice(1_000, invoice_date=date(2026, 4, 1))
        make_invoice(2_000, invoice_date=date(2027, 3, 31))
        make_invoice(4_000, invoice_date=date(2026, 3, 31))  # previous FY
        make_invoice(8_000, invoice_date=date(2027, 4, 1))  # next FY

        assert analytics.revenue_summary(ws.id, *FY)["total_paise"] == 3_000

    def test_excludes_pending_archived_other_directions_and_currencies(
        self, ws, make_invoice, supplier
    ):
        make_invoice(1_000)
        make_invoice(2_000, review_status="pending_review")
        make_invoice(4_000, is_archived=True)
        make_invoice(8_000, currency="USD")
        make_invoice(16_000, direction="outgoing", party=supplier)

        assert analytics.revenue_summary(ws.id, *FY)["total_paise"] == 1_000
        assert analytics.cost_summary(ws.id, *FY)["total_paise"] == 16_000

    def test_overpayment_does_not_hide_other_outstanding(self, ws, make_invoice, pay):
        a = make_invoice(10_000)
        make_invoice(10_000)
        pay(a, 15_000)

        result = analytics.revenue_summary(ws.id, *FY)
        assert result["outstanding_paise"] == 10_000
        assert result["collected_paise"] == 15_000

    def test_other_workspace_is_invisible(self, ws, other_user, make_invoice):
        other_ws = other_user.profile.workspace
        other_party = Party.objects.create(workspace=other_ws, type="customer", display_name="X")
        make_invoice(5_000, party=other_party, workspace=other_ws, created_by=other_user)

        assert analytics.revenue_summary(ws.id, *FY)["total_paise"] == 0
        assert analytics.revenue_summary(other_ws.id, *FY)["total_paise"] == 5_000

    def test_cost_summary_has_paid_alias(self, ws, make_invoice, supplier, pay):
        bill = make_invoice(30_000, direction="outgoing", party=supplier)
        pay(bill, 10_000)
        result = analytics.cost_summary(ws.id, *FY)
        assert result["paid_paise"] == result["collected_paise"] == 10_000
        assert result["outstanding_paise"] == 20_000


# --- aging -----------------------------------------------------------------------------


def by_key(buckets):
    return {b["key"]: b for b in buckets}


class TestReceivablesAging:
    def test_buckets(self, ws, make_invoice, pay):
        current = make_invoice(1_000, due_date=TODAY)  # due today: not past due
        d1 = make_invoice(2_000, due_date=days_ago(1))
        d30 = make_invoice(3_000, due_date=days_ago(30))
        d31 = make_invoice(4_000, due_date=days_ago(31))
        d75 = make_invoice(5_000, due_date=days_ago(75))
        d90 = make_invoice(6_000, due_date=days_ago(90))
        d91 = make_invoice(7_000, due_date=days_ago(91))
        none = make_invoice(8_000)
        partial = make_invoice(9_000, due_date=days_ago(200))
        paid = make_invoice(10_000, due_date=days_ago(200))
        pay(partial, 4_000)
        pay(paid, 10_000)

        buckets = by_key(analytics.receivables_aging(ws.id))

        assert [b["key"] for b in analytics.receivables_aging(ws.id)] == analytics.AGING_KEYS
        assert buckets["current"]["invoice_ids"] == [str(current.id)]
        assert set(buckets["1_30"]["invoice_ids"]) == {str(d1.id), str(d30.id)}
        assert buckets["31_60"]["invoice_ids"] == [str(d31.id)]
        assert set(buckets["61_90"]["invoice_ids"]) == {str(d75.id), str(d90.id)}
        assert set(buckets["90_plus"]["invoice_ids"]) == {str(d91.id), str(partial.id)}
        assert buckets["no_due_date"]["invoice_ids"] == [str(none.id)]
        assert buckets["90_plus"]["total_paise"] == 7_000 + 5_000  # partial: outstanding only
        assert buckets["90_plus"]["count"] == 2
        assert buckets["1_30"]["total_paise"] == 5_000
        assert str(paid.id) not in sum((b["invoice_ids"] for b in buckets.values()), [])

    def test_no_due_date_bucket(self, ws, make_invoice):
        inv = make_invoice(4_200)
        bucket = by_key(analytics.receivables_aging(ws.id))["no_due_date"]
        assert bucket == {
            "key": "no_due_date",
            "label": "No due date",
            "days_min": None,
            "days_max": None,
            "count": 1,
            "total_paise": 4_200,
            "invoice_ids": [str(inv.id)],
        }

    def test_as_of_ignores_later_invoices_and_payments(self, ws, make_invoice, pay):
        inv = make_invoice(10_000, invoice_date=days_ago(60), due_date=days_ago(45))
        pay(inv, 10_000, on=days_ago(5))
        make_invoice(3_000, invoice_date=days_ago(2), due_date=days_ago(1))

        as_of = days_ago(10)  # before the payment and the second invoice
        buckets = by_key(analytics.receivables_aging(ws.id, as_of))
        assert buckets["31_60"]["invoice_ids"] == [str(inv.id)]
        assert sum(b["count"] for b in buckets.values()) == 1

    def test_payables_are_separate(self, ws, make_invoice, supplier):
        make_invoice(1_000, due_date=days_ago(10))
        bill = make_invoice(2_000, direction="outgoing", party=supplier, due_date=days_ago(10))
        assert by_key(analytics.payables_aging(ws.id))["1_30"]["invoice_ids"] == [str(bill.id)]

    def test_aging_invoices_lists_most_overdue_first(self, ws, make_invoice):
        newer = make_invoice(1_000, due_date=days_ago(100))
        older = make_invoice(2_000, due_date=days_ago(300))
        rows = analytics.aging_invoices(ws.id, "incoming")
        assert [r["id"] for r in rows] == [str(older.id), str(newer.id)]
        assert rows[0]["days_overdue"] == 300
        assert rows[0]["outstanding_paise"] == 2_000


# --- trend -----------------------------------------------------------------------------


class TestRevenueTrend:
    def test_months_are_zero_filled_and_split(self, ws, make_invoice, supplier, pay):
        inv = make_invoice(10_000, invoice_date=date(2026, 11, 3))
        pay(inv, 4_000, on=date(2026, 12, 1))
        make_invoice(7_000, direction="outgoing", party=supplier, invoice_date=date(2026, 12, 2))

        trend = analytics.monthly_revenue_trend(ws.id, months=3)

        assert [m["month_label"] for m in trend] == ["Oct 2026", "Nov 2026", "Dec 2026"]
        assert [m["revenue_paise"] for m in trend] == [0, 10_000, 0]
        assert [m["collected_paise"] for m in trend] == [0, 0, 4_000]
        assert [m["cost_paise"] for m in trend] == [0, 0, 7_000]


# --- GST -------------------------------------------------------------------------------


class TestGstSummary:
    def test_output_and_input_split_by_rate(self, ws, make_invoice, supplier):
        sale = make_invoice(1, invoice_date=date(2026, 11, 1))
        line(sale, 1800, 100_000, 18_000)
        line(sale, 500, 20_000, 1_000)
        sale2 = make_invoice(1, invoice_date=date(2026, 11, 5))
        line(sale2, 1800, 50_000, 9_000)
        bill = make_invoice(1, direction="outgoing", party=supplier, invoice_date=date(2026, 10, 9))
        line(bill, 1200, 40_000, 4_800)
        # Outside the quarter: ignored.
        old = make_invoice(1, invoice_date=date(2026, 9, 30))
        line(old, 1800, 999_000, 99_000)

        result = analytics.gst_summary(ws.id, date(2026, 10, 1), date(2026, 12, 31))

        assert result["output_gst"] == [
            {"rate_bps": 500, "rate_percent": 5.0, "taxable_paise": 20_000, "tax_paise": 1_000},
            {"rate_bps": 1800, "rate_percent": 18.0, "taxable_paise": 150_000, "tax_paise": 27_000},
        ]
        assert result["input_gst"] == [
            {"rate_bps": 1200, "rate_percent": 12.0, "taxable_paise": 40_000, "tax_paise": 4_800},
        ]
        assert result["net_liability_paise"] == 28_000 - 4_800

    def test_invoices_without_lines_use_header_tax(self, ws, make_invoice):
        make_invoice(11_800, tax_amount_paise=1_800)
        result = analytics.gst_summary(ws.id, *FY)
        assert result["output_gst"] == [
            {"rate_bps": None, "rate_percent": None, "taxable_paise": 10_000, "tax_paise": 1_800}
        ]


# --- cash flow -------------------------------------------------------------------------


class TestCashFlow:
    def test_in_and_out(self, ws, make_invoice, supplier, pay):
        sale = make_invoice(100_000)
        bill = make_invoice(80_000, direction="outgoing", party=supplier)
        pay(sale, 60_000, on=date(2026, 11, 20))
        pay(sale, 10_000, on=date(2026, 12, 2))
        pay(bill, 30_000, on=date(2026, 12, 3))
        pay(sale, 5_000, on=date(2026, 9, 30))  # outside the range

        result = analytics.cash_flow_actual(ws.id, date(2026, 11, 1), TODAY)

        assert result["cash_in_paise"] == 70_000
        assert result["cash_out_paise"] == 30_000
        assert result["net_paise"] == 40_000
        assert result["by_month"] == [
            {
                "year": 2026,
                "month": 11,
                "month_label": "Nov 2026",
                "cash_in_paise": 60_000,
                "cash_out_paise": 0,
                "net_paise": 60_000,
            },
            {
                "year": 2026,
                "month": 12,
                "month_label": "Dec 2026",
                "cash_in_paise": 10_000,
                "cash_out_paise": 30_000,
                "net_paise": -20_000,
            },
        ]

    def test_payments_on_archived_invoices_still_count(self, ws, make_invoice, pay):
        inv = make_invoice(10_000)
        pay(inv, 10_000)
        Invoice.objects.filter(pk=inv.pk).update(is_archived=True)
        assert analytics.cash_flow_actual(ws.id, *FY)["cash_in_paise"] == 10_000


# --- party statement -------------------------------------------------------------------


class TestPartyStatement:
    def test_opening_running_and_closing_balance(self, ws, make_invoice, pay, customer):
        before = make_invoice(50_000, invoice_date=date(2026, 3, 15))
        pay(before, 20_000, on=date(2026, 3, 20))
        inv = make_invoice(100_000, invoice_date=date(2026, 5, 1))
        pay(inv, 30_000, on=date(2026, 5, 10))
        pay(before, 30_000, on=date(2026, 5, 10))
        make_invoice(999, invoice_date=date(2027, 4, 2))  # after the period

        result = analytics.party_statement(ws.id, customer.id, *FY)

        assert result["party"] == {
            "id": str(customer.id),
            "name": "Sharma Textiles",
            "email": "",
        }
        assert result["opening_balance_paise"] == 30_000
        assert [
            (e["type"], e["debit_paise"], e["credit_paise"], e["balance_paise"])
            for e in result["entries"]
        ] == [
            ("invoice", 100_000, 0, 130_000),
            ("payment_received", 0, 30_000, 100_000),
            ("payment_received", 0, 30_000, 70_000),
        ]
        assert result["closing_balance_paise"] == 70_000

    def test_supplier_bills_are_credits(self, ws, make_invoice, pay, supplier):
        bill = make_invoice(40_000, direction="outgoing", party=supplier)
        pay(bill, 15_000)
        result = analytics.party_statement(ws.id, supplier.id, *FY)
        assert [(e["type"], e["balance_paise"]) for e in result["entries"]] == [
            ("bill", -40_000),
            ("payment_made", -25_000),
        ]

    def test_other_workspace_party_is_not_found(self, ws, other_user):
        other = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Other"
        )
        with pytest.raises(Party.DoesNotExist):
            analytics.party_statement(ws.id, other.id, *FY)


# --- estimates -------------------------------------------------------------------------


def sent_at(day: date, hour=10) -> datetime:
    return datetime(day.year, day.month, day.day, hour, tzinfo=UTC)


class TestEstimateConversion:
    @pytest.fixture
    def estimate(self, ws, customer):
        counter = iter(range(1, 1000))

        def _make(total=10_000, sent=TODAY - timedelta(days=20), **fields):
            return Estimate.objects.create(
                workspace=ws,
                party=customer,
                estimate_number=f"EST-{next(counter):03d}",
                estimate_date=sent or TODAY,
                sent_at=sent_at(sent) if sent else None,
                total_paise=total,
                **fields,
            )

        return _make

    def test_rate_is_accepted_over_sent(self, ws, estimate, make_invoice):
        sent = TODAY - timedelta(days=20)
        estimate(accepted_at=sent_at(sent + timedelta(days=4)), total=30_000)
        estimate(
            accepted_at=sent_at(sent + timedelta(days=2)),
            converted_invoice=make_invoice(5_000),
            total=20_000,
        )
        estimate(rejected_at=sent_at(sent + timedelta(days=1)))
        estimate()  # pending
        estimate(valid_until=TODAY - timedelta(days=1))  # expired
        estimate(sent=None)  # draft: never sent, not counted

        result = analytics.estimate_conversion(ws.id, *FY)

        assert result == {
            "total_sent": 5,
            "accepted": 2,
            "rejected": 1,
            "pending": 1,
            "expired": 1,
            "converted_to_invoice": 1,
            "conversion_rate_percent": 40.0,  # 2 / 5 * 100
            "avg_days_to_accept": 3.0,
            "total_value_paise": 50_000,
        }

    def test_no_estimates(self, ws):
        result = analytics.estimate_conversion(ws.id, *FY)
        assert result["conversion_rate_percent"] == 0.0
        assert result["avg_days_to_accept"] is None


# --- dashboard -------------------------------------------------------------------------

KPI_KEYS = {
    "revenue_this_month_paise",
    "revenue_last_month_paise",
    "revenue_change_percent",
    "outstanding_receivables_paise",
    "outstanding_receivables_count",
    "overdue_paise",
    "overdue_count",
    "overdue_avg_days",
    "collected_this_week_paise",
    "payables_due_this_week_paise",
    "estimate_conversion_rate_30d",
}


class TestDashboardKpis:
    def test_returns_all_keys(self, ws):
        assert KPI_KEYS <= set(analytics.dashboard_kpis(ws.id))

    def test_values(self, ws, make_invoice, supplier, pay):
        make_invoice(30_000, invoice_date=date(2026, 12, 1))
        make_invoice(20_000, invoice_date=date(2026, 11, 5), due_date=days_ago(10))
        old = make_invoice(10_000, invoice_date=date(2026, 9, 1), due_date=days_ago(40))
        pay(old, 4_000, on=TODAY - timedelta(days=1))  # Thursday: this week
        make_invoice(9_000, direction="outgoing", party=supplier, due_date=TODAY + timedelta(2))

        kpis = analytics.dashboard_kpis(ws.id)

        assert kpis["revenue_this_month_paise"] == 30_000
        assert kpis["revenue_last_month_paise"] == 20_000
        assert kpis["revenue_change_percent"] == 50.0
        assert kpis["outstanding_receivables_paise"] == 30_000 + 20_000 + 6_000
        assert kpis["outstanding_receivables_count"] == 3
        assert kpis["overdue_paise"] == 26_000
        assert kpis["overdue_count"] == 2
        assert kpis["overdue_avg_days"] == 25.0
        assert kpis["collected_this_week_paise"] == 4_000
        assert kpis["payables_due_this_week_paise"] == 9_000

    def test_month_to_date_revenue(self, ws, make_invoice):
        # 17D moved the dashboard alerts to services/alert_engine; the revenue comparison
        # they used lives on here.
        make_invoice(100_000, invoice_date=date(2026, 11, 3))
        make_invoice(50_000, invoice_date=date(2026, 11, 20))  # after the same day last month
        make_invoice(10_000, invoice_date=date(2026, 12, 3))

        mtd = analytics.month_to_date_revenue(ws.id, TODAY)

        assert mtd["this_month_paise"] == 10_000
        assert mtd["last_month_paise"] == 100_000
        assert mtd["change_percent"] == -90.0


# --- dashboard periods ------------------------------------------------------------------


class TestResolvePeriod:
    def test_weekly_is_monday_to_sunday(self):
        start, end = analytics.resolve_period("weekly", TODAY)  # Friday 11 Dec 2026
        assert start == date(2026, 12, 7)
        assert start.weekday() == 0
        assert end == date(2026, 12, 13)
        assert end.weekday() == 6

    def test_fiscal_year_in_march_starts_previous_april(self):
        assert analytics.resolve_period("fiscal_year", date(2027, 3, 31)) == (
            date(2026, 4, 1),
            date(2027, 3, 31),
        )

    def test_fiscal_year_in_april_starts_this_april(self):
        assert analytics.resolve_period("fiscal_year", date(2027, 4, 1)) == (
            date(2027, 4, 1),
            date(2028, 3, 31),
        )

    @pytest.mark.parametrize(
        ("today", "last_day"), [(date(2027, 2, 10), 28), (date(2028, 2, 10), 29)]
    )
    def test_monthly_february_last_day(self, today, last_day):
        assert analytics.resolve_period("monthly", today) == (
            today.replace(day=1),
            date(today.year, 2, last_day),
        )

    @pytest.mark.parametrize("period", ["invalid", "", None, "MONTHLY"])
    def test_invalid_is_current_month(self, period):
        assert analytics.resolve_period(period, TODAY) == (date(2026, 12, 1), date(2026, 12, 31))

    def test_yearly_is_calendar_year(self):
        assert analytics.resolve_period("yearly", TODAY) == (date(2026, 1, 1), date(2026, 12, 31))

    @pytest.mark.parametrize(
        ("period", "start", "expected"),
        [
            ("weekly", date(2026, 12, 7), (date(2026, 11, 30), date(2026, 12, 6))),
            ("monthly", date(2026, 3, 1), (date(2026, 2, 1), date(2026, 2, 28))),
            ("monthly", date(2027, 1, 1), (date(2026, 12, 1), date(2026, 12, 31))),
            ("yearly", date(2026, 1, 1), (date(2025, 1, 1), date(2025, 12, 31))),
            ("fiscal_year", date(2026, 4, 1), (date(2025, 4, 1), date(2026, 3, 31))),
        ],
    )
    def test_previous_period(self, period, start, expected):
        assert analytics.previous_period(period, start) == expected

    @pytest.mark.parametrize(
        ("period", "labels"),
        [
            ("weekly", ("Week of 7 Dec", "vs prev week")),
            ("monthly", ("Dec 2026", "vs Nov 2026")),
            ("yearly", ("2026", "vs 2025")),
            ("fiscal_year", ("FY 2026–27", "vs FY 2025–26")),
        ],
    )
    def test_labels(self, period, labels):
        start, _ = analytics.resolve_period(period, TODAY)
        assert analytics.period_labels(period, start) == labels

    def test_fiscal_year_label_century(self):
        assert analytics.fiscal_year_label(2099) == "FY 2099–00"


class TestDashboardPeriods:
    @pytest.fixture
    def data(self, ws, make_invoice, supplier, pay):
        make_invoice(30_000, invoice_date=date(2026, 12, 8))  # this week
        make_invoice(20_000, invoice_date=date(2026, 12, 1))  # this month, last week
        make_invoice(40_000, invoice_date=date(2026, 11, 2))  # last month
        early = make_invoice(10_000, invoice_date=date(2026, 5, 1))  # this FY and year
        make_invoice(5_000, invoice_date=date(2026, 2, 1))  # last FY, this year
        make_invoice(7_000, invoice_date=date(2025, 6, 1))  # last year and last FY
        pay(early, 1_000, on=date(2026, 6, 1))
        pay(early, 2_000, on=date(2026, 12, 9))
        make_invoice(9_000, direction="outgoing", party=supplier, due_date=date(2026, 12, 20))

    @pytest.mark.parametrize(
        ("period", "revenue", "previous", "collected", "payables"),
        [
            ("weekly", 30_000, 20_000, 2_000, 0),
            ("monthly", 50_000, 40_000, 2_000, 9_000),
            ("yearly", 105_000, 7_000, 3_000, 9_000),
            ("fiscal_year", 100_000, 12_000, 3_000, 9_000),
        ],
    )
    def test_period_figures(self, ws, data, period, revenue, previous, collected, payables):
        kpis = analytics.dashboard_kpis(ws.id, period)

        assert kpis["period"] == period
        assert kpis["period_revenue_paise"] == revenue
        assert kpis["previous_period_revenue_paise"] == previous
        assert kpis["period_collected_paise"] == collected
        assert kpis["period_payables_due_paise"] == payables
        # the fixed-window keys don't move with the period
        assert kpis["revenue_this_month_paise"] == 50_000
        assert kpis["collected_this_week_paise"] == 2_000

    def test_monthly_matches_the_fixed_month_keys(self, ws, data):
        kpis = analytics.dashboard_kpis(ws.id)
        assert kpis["period_revenue_change_percent"] == kpis["revenue_change_percent"] == 25.0
        assert (kpis["period_from"], kpis["period_to"]) == ("2026-12-01", "2026-12-31")

    def test_api_period_param(self, auth_client, data):
        data_ = auth_client.get("/api/dashboard/?period=fiscal_year").json()["data"]
        assert data_["period_label"] == "FY 2026–27"
        assert data_["comparison_label"] == "vs FY 2025–26"
        assert data_["period_revenue_paise"] == 100_000

    @pytest.mark.parametrize("query", ["?period=bogus", "?period=", ""])
    def test_api_invalid_or_missing_period_is_monthly(self, auth_client, query):
        response = auth_client.get(f"/api/dashboard/{query}")
        assert response.status_code == 200
        data_ = response.json()["data"]
        assert data_["period"] == "monthly"
        assert data_["period_label"] == "Dec 2026"
        assert data_["comparison_label"] == "vs Nov 2026"


# --- API ---------------------------------------------------------------------------------


class TestReportApi:
    @pytest.mark.parametrize(
        "url",
        [
            "/api/reports/pl/",
            "/api/reports/receivables-aging/",
            "/api/reports/payables-aging/",
            "/api/reports/gst-summary/",
            "/api/reports/cash-flow/",
            "/api/reports/estimate-conversion/",
            "/api/reports/revenue-trend/",
            "/api/dashboard/",
        ],
    )
    def test_endpoints_respond(self, auth_client, url):
        response = auth_client.get(url)
        assert response.status_code == 200, response.json()
        assert "data" in response.json()

    def test_requires_login(self, api_client):
        assert api_client.get("/api/reports/pl/").status_code in (401, 403)

    def test_pl_defaults_to_fiscal_year_and_returns_paise(self, auth_client, make_invoice):
        make_invoice(12_345)
        data = auth_client.get("/api/reports/pl/").json()["data"]
        assert (data["date_from"], data["date_to"]) == ("2026-04-01", "2027-03-31")
        assert data["revenue"]["total_paise"] == 12_345
        assert data["net_profit_paise"] == 12_345

    def test_gst_defaults_to_current_quarter(self, auth_client):
        data = auth_client.get("/api/reports/gst-summary/").json()["data"]
        assert (data["date_from"], data["date_to"]) == ("2026-10-01", "2026-12-31")

    def test_bad_dates_are_422(self, auth_client):
        response = auth_client.get("/api/reports/pl/?date_from=2026-05-01&date_to=2026-04-01")
        assert response.status_code == 422
        assert auth_client.get("/api/reports/pl/?date_from=nope").status_code == 422

    def test_trend_months_limit(self, auth_client):
        assert auth_client.get("/api/reports/revenue-trend/?months=25").status_code == 422
        data = auth_client.get("/api/reports/revenue-trend/?months=24").json()["data"]
        assert len(data) == 24

    def test_party_statement_requires_party(self, auth_client):
        assert auth_client.get("/api/reports/party-statement/").status_code == 422

    def test_party_statement_other_workspace_is_403(self, auth_client, other_user):
        other = Party.objects.create(
            workspace=other_user.profile.workspace, type="customer", display_name="Other"
        )
        response = auth_client.get(f"/api/reports/party-statement/?party_id={other.id}")
        assert response.status_code == 403

    def test_party_statement(self, auth_client, customer, make_invoice):
        make_invoice(5_000)
        response = auth_client.get(f"/api/reports/party-statement/?party_id={customer.id}")
        assert response.status_code == 200
        assert response.json()["data"]["closing_balance_paise"] == 5_000


class TestReportExport:
    REPORTS = [
        "pl",
        "receivables-aging",
        "payables-aging",
        "gst-summary",
        "cash-flow",
        "estimate-conversion",
        "revenue-trend",
    ]

    @pytest.mark.parametrize("report", REPORTS)
    def test_csv_has_attachment_header(self, auth_client, make_invoice, report):
        make_invoice(123_456_78, due_date=days_ago(120))
        response = auth_client.get(f"/api/reports/{report}/export/?format=csv")
        assert response.status_code == 200
        assert response["Content-Type"] == "text/csv; charset=utf-8"
        disposition = response["Content-Disposition"]
        assert disposition.startswith(f'attachment; filename="{report}_')
        assert disposition.endswith('.csv"')

    @pytest.mark.parametrize("report", REPORTS)
    def test_pdf_content_type(self, auth_client, make_invoice, report):
        make_invoice(123_456_78, due_date=days_ago(120))
        response = auth_client.get(f"/api/reports/{report}/export/?format=pdf")
        assert response.status_code == 200
        assert response["Content-Type"] == "application/pdf"
        assert response.content.startswith(b"%PDF")
        assert response["Content-Disposition"].endswith('.pdf"')

    def test_csv_amounts_are_formatted_rupees(self, auth_client, make_invoice):
        make_invoice(123_456_78)
        body = auth_client.get("/api/reports/pl/export/?format=csv").content.decode("utf-8")
        assert body.startswith("﻿")
        assert "₹1,23,456.78" in body

    def test_party_statement_export(self, auth_client, customer, make_invoice):
        make_invoice(5_000)
        url = f"/api/reports/party-statement/export/?format=pdf&party_id={customer.id}"
        assert auth_client.get(url)["Content-Type"] == "application/pdf"

    def test_bad_format_and_unknown_report(self, auth_client):
        assert auth_client.get("/api/reports/pl/export/?format=xlsx").status_code == 422
        assert auth_client.get("/api/reports/pl/export/").status_code == 422
        assert auth_client.get("/api/reports/nope/export/?format=csv").status_code == 404

    def test_export_is_audited(self, auth_client, ws):
        from apps.workspaces.models import AuditLog

        auth_client.get("/api/reports/cash-flow/export/?format=csv")
        entry = AuditLog.objects.get(workspace=ws, action="report_export")
        assert entry.changes["report"] == "cash-flow"
        assert entry.changes["format"] == "csv"
