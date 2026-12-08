"""GET /api/invoices/ filters: payment/timing status, direction, invoice_date range, sort."""

from datetime import date, timedelta
from unittest import mock

import pytest

pytestmark = pytest.mark.django_db

URL = "/api/invoices/"
TODAY = date(2026, 12, 7)


@pytest.fixture(autouse=True)
def frozen_today():
    with mock.patch("apps.invoices.services.today_in_tz", return_value=TODAY):
        yield


def days(n: int) -> str:
    return str(TODAY + timedelta(days=n))


def pay(client, invoice_id, amount):
    response = client.post(
        f"{URL}{invoice_id}/payments/",
        {"amount": amount, "payment_date": str(TODAY), "method": "upi"},
        format="json",
    )
    assert response.status_code == 201, response.json()


def numbers(client, query: str) -> set[str]:
    response = client.get(URL + query)
    assert response.status_code == 200, response.json()
    return {row["invoice_number"] for row in response.json()["data"]}


@pytest.fixture
def invoices(auth_client, make_confirmed_invoice, upload):
    """A spread of statuses, directions and dates (total ₹1,000 each)."""
    make = make_confirmed_invoice
    specs = {
        # number: (fields, amount paid)
        "UNPAID-OVERDUE": ({"due_date": days(-5), "invoice_date": "2026-03-10"}, None),
        "UNPAID-DUESOON": ({"due_date": days(3), "invoice_date": "2026-06-30"}, None),
        "UNPAID-NOTDUE-OUT": (
            {"due_date": days(60), "invoice_date": "2026-07-01", "direction": "outgoing"},
            None,
        ),
        "UNPAID-NODATE": ({"invoice_date": "2026-01-01"}, None),
        "PARTIAL-OVERDUE": ({"due_date": days(-1), "invoice_date": "2025-12-31"}, "400.00"),
        "PAID": ({"due_date": days(-10), "invoice_date": "2026-02-15"}, "1000.00"),
        "PAID-OUT": ({"invoice_date": "2026-05-05", "direction": "outgoing"}, "1000.00"),
    }
    for number, (fields, paid) in specs.items():
        inv = make(invoice_number=number, total="1000.00", **fields)
        if paid:
            pay(auth_client, inv["id"], paid)
    # Never listed: a pending invoice and an archived one.
    upload()
    archived = make(invoice_number="ARCHIVED-UNPAID", total="1000.00", due_date=days(-5))
    auth_client.post(f"{URL}{archived['id']}/archive/")


class TestPaymentStatus:
    def test_paid(self, auth_client, invoices):
        assert numbers(auth_client, "?payment_status=paid") == {"PAID", "PAID-OUT"}

    def test_unpaid(self, auth_client, invoices):
        assert numbers(auth_client, "?payment_status=unpaid") == {
            "UNPAID-OVERDUE",
            "UNPAID-DUESOON",
            "UNPAID-NOTDUE-OUT",
            "UNPAID-NODATE",
        }

    def test_partially_paid(self, auth_client, invoices):
        assert numbers(auth_client, "?payment_status=partially_paid") == {"PARTIAL-OVERDUE"}

    def test_rows_report_matching_status(self, auth_client, invoices):
        rows = auth_client.get(URL + "?payment_status=paid").json()["data"]
        assert {r["payment_status"] for r in rows} == {"paid"}


class TestTimingStatus:
    def test_overdue(self, auth_client, invoices):
        # Paid invoices are never overdue, even past their due date; archived are hidden.
        assert numbers(auth_client, "?timing_status=overdue") == {
            "UNPAID-OVERDUE",
            "PARTIAL-OVERDUE",
        }

    def test_due_soon(self, auth_client, invoices):
        assert numbers(auth_client, "?timing_status=due_soon") == {"UNPAID-DUESOON"}

    def test_not_due_and_no_due_date(self, auth_client, invoices):
        assert numbers(auth_client, "?timing_status=not_due") == {"UNPAID-NOTDUE-OUT"}
        assert numbers(auth_client, "?timing_status=no_due_date") == {"UNPAID-NODATE"}

    def test_overdue_count_for_nav_badge(self, auth_client, invoices):
        body = auth_client.get(URL + "?timing_status=overdue&page_size=1").json()
        assert body["meta"]["total"] == 2
        assert len(body["data"]) == 1

    def test_archived_overdue_only_in_archived_view(self, auth_client, invoices):
        assert numbers(auth_client, "?timing_status=overdue&archived=true") == {"ARCHIVED-UNPAID"}


class TestDirectionAndDates:
    def test_direction_incoming(self, auth_client, invoices):
        result = numbers(auth_client, "?direction=incoming")
        assert "UNPAID-NOTDUE-OUT" not in result and "PAID-OUT" not in result
        assert len(result) == 5

    def test_date_range_inclusive(self, auth_client, invoices):
        assert numbers(auth_client, "?date_from=2026-01-01&date_to=2026-06-30") == {
            "UNPAID-NODATE",  # 2026-01-01, the first day
            "PAID",
            "UNPAID-OVERDUE",
            "PAID-OUT",
            "UNPAID-DUESOON",  # 2026-06-30, the last day
        }

    def test_open_ended_ranges(self, auth_client, invoices):
        assert numbers(auth_client, "?date_from=2026-06-30") == {
            "UNPAID-DUESOON",
            "UNPAID-NOTDUE-OUT",
        }
        assert numbers(auth_client, "?date_to=2025-12-31") == {"PARTIAL-OVERDUE"}

    def test_invoices_without_a_date_never_match_a_range(self, auth_client, make_confirmed_invoice):
        make_confirmed_invoice(invoice_number="UNDATED")
        assert numbers(auth_client, "?date_from=2000-01-01") == set()


class TestCombined:
    def test_unpaid_and_incoming(self, auth_client, invoices):
        assert numbers(auth_client, "?payment_status=unpaid&direction=incoming") == {
            "UNPAID-OVERDUE",
            "UNPAID-DUESOON",
            "UNPAID-NODATE",
        }

    def test_status_direction_dates_and_search(self, auth_client, invoices):
        query = "?payment_status=unpaid&direction=incoming&date_from=2026-03-01&search=over"
        assert numbers(auth_client, query) == {"UNPAID-OVERDUE"}

    def test_payment_and_timing_together(self, auth_client, invoices):
        assert numbers(auth_client, "?payment_status=partially_paid&timing_status=overdue") == {
            "PARTIAL-OVERDUE"
        }

    def test_filtered_pagination_meta(self, auth_client, invoices):
        body = auth_client.get(URL + "?payment_status=unpaid&page_size=2").json()
        assert body["meta"]["total"] == 4 and len(body["data"]) == 2

    def test_sorted_filtered_results(self, auth_client, invoices):
        rows = auth_client.get(URL + "?payment_status=unpaid&sort=-due_date").json()["data"]
        assert [r["invoice_number"] for r in rows] == [
            "UNPAID-NOTDUE-OUT",
            "UNPAID-DUESOON",
            "UNPAID-OVERDUE",
            "UNPAID-NODATE",  # no due date sorts last when descending
        ]


class TestStatusMovesAfterPayment:
    def test_paying_in_full_moves_invoice_to_paid(self, auth_client, make_confirmed_invoice):
        inv = make_confirmed_invoice(invoice_number="MOVER", total="500.00", due_date=days(-2))
        assert numbers(auth_client, "?timing_status=overdue") == {"MOVER"}
        pay(auth_client, inv["id"], "500.00")
        assert numbers(auth_client, "?timing_status=overdue") == set()
        assert numbers(auth_client, "?payment_status=paid") == {"MOVER"}


class TestValidation:
    @pytest.mark.parametrize(
        ("query", "field"),
        [
            ("?payment_status=overdue", "payment_status"),
            ("?timing_status=paid", "timing_status"),
            ("?direction=sideways", "direction"),
            ("?date_from=2026-13-01", "date_from"),
            ("?date_from=01/01/2026", "date_from"),
            ("?date_to=2026-1-5", "date_to"),
            ("?date_from=2026-06-30&date_to=2026-01-01", "date_to"),
            ("?sort=amount", "sort"),
        ],
    )
    def test_invalid_filters_are_422(self, auth_client, query, field):
        response = auth_client.get(URL + query)
        assert response.status_code == 422
        assert field in response.json()["error"]["fields"]

    def test_blank_filters_are_ignored(self, auth_client, make_confirmed_invoice):
        make_confirmed_invoice(invoice_number="ANY")
        query = "?payment_status=&timing_status=&direction=&date_from=&date_to="
        assert numbers(auth_client, query) == {"ANY"}

    @pytest.mark.parametrize("sort", ["invoice_date", "due_date", "total_paise", "invoice_number"])
    def test_all_sort_fields_both_directions(self, auth_client, invoices, sort):
        for value in (sort, f"-{sort}"):
            assert auth_client.get(f"{URL}?sort={value}").status_code == 200

    def test_filters_scoped_to_workspace(self, other_client, invoices):
        assert numbers(other_client, "?payment_status=unpaid") == set()
