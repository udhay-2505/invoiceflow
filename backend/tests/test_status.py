from datetime import date, timedelta

import pytest
from django.contrib.contenttypes.models import ContentType
from django.db.models import DateField, IntegerField, Value

from utils.status import derive_status, due_soon_cutoff, status_annotations

TODAY = date(2026, 11, 28)
WINDOW = 7
TOTAL = 100_000  # ₹1,000.00


def days(n: int) -> date:
    return TODAY + timedelta(days=n)


# (id, paid, due_date, payment_status, timing_status, display_badge)
CASES = [
    # unpaid x every timing branch
    ("unpaid-no-due-date", 0, None, "unpaid", "no_due_date", "unpaid"),
    ("unpaid-overdue", 0, days(-1), "unpaid", "overdue", "overdue"),
    ("unpaid-due-today", 0, days(0), "unpaid", "due_soon", "unpaid"),
    ("unpaid-due-soon", 0, days(3), "unpaid", "due_soon", "unpaid"),
    ("unpaid-due-at-window-edge", 0, days(WINDOW), "unpaid", "due_soon", "unpaid"),
    ("unpaid-not-due", 0, days(WINDOW + 1), "unpaid", "not_due", "unpaid"),
    # partially paid x every timing branch
    ("partial-no-due-date", 1, None, "partially_paid", "no_due_date", "partially_paid"),
    ("partial-overdue", 40_000, days(-30), "partially_paid", "overdue", "overdue"),
    ("partial-due-today", 40_000, days(0), "partially_paid", "due_soon", "partially_paid"),
    ("partial-due-soon", 99_999, days(2), "partially_paid", "due_soon", "partially_paid"),
    ("partial-not-due", 40_000, days(60), "partially_paid", "not_due", "partially_paid"),
    # paid: never has a timing status, never overdue
    ("paid-exact-overdue-date", TOTAL, days(-30), "paid", None, "paid"),
    ("paid-exact-no-due-date", TOTAL, None, "paid", None, "paid"),
    ("paid-exact-due-soon", TOTAL, days(1), "paid", None, "paid"),
    ("paid-exact-not-due", TOTAL, days(60), "paid", None, "paid"),
    ("overpaid-overdue-date", TOTAL + 5_000, days(-30), "paid", None, "paid"),
]


@pytest.mark.parametrize(
    ("paid", "due", "payment_status", "timing_status", "badge"),
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
def test_derive_status_branches(paid, due, payment_status, timing_status, badge):
    status = derive_status(TOTAL, paid, due, TODAY, WINDOW)
    assert status.payment_status == payment_status
    assert status.timing_status == timing_status
    assert status.display_badge == badge


class TestDeriveStatusDetails:
    def test_paid_is_never_overdue(self):
        for paid in (TOTAL, TOTAL + 1, TOTAL * 3):
            for due in (days(-365), days(-1), days(0), None):
                status = derive_status(TOTAL, paid, due, TODAY, WINDOW)
                assert status.payment_status == "paid"
                assert status.timing_status is None
                assert status.display_badge == "paid"
                assert status.days_overdue is None

    def test_balances_unpaid(self):
        status = derive_status(TOTAL, 0, None, TODAY, WINDOW)
        assert (status.amount_paid_paise, status.outstanding_paise, status.overpaid_paise) == (
            0,
            TOTAL,
            0,
        )

    def test_balances_partial(self):
        status = derive_status(TOTAL, 30_000, None, TODAY, WINDOW)
        assert (status.outstanding_paise, status.overpaid_paise) == (70_000, 0)

    def test_balances_exactly_paid(self):
        status = derive_status(TOTAL, TOTAL, None, TODAY, WINDOW)
        assert (status.outstanding_paise, status.overpaid_paise) == (0, 0)

    def test_overpayment_floors_outstanding_and_reports_excess(self):
        status = derive_status(TOTAL, TOTAL + 5_000, days(-10), TODAY, WINDOW)
        assert status.outstanding_paise == 0
        assert status.overpaid_paise == 5_000

    def test_overdue_by_n_days(self):
        status = derive_status(TOTAL, 0, days(-12), TODAY, WINDOW)
        assert status.days_overdue == 12
        assert status.days_until_due is None

    def test_due_in_n_days(self):
        assert derive_status(TOTAL, 0, days(5), TODAY, WINDOW).days_until_due == 5
        assert derive_status(TOTAL, 0, days(40), TODAY, WINDOW).days_until_due == 40

    def test_due_today_is_due_in_zero_days_not_overdue(self):
        status = derive_status(TOTAL, 0, TODAY, TODAY, WINDOW)
        assert status.timing_status == "due_soon"
        assert status.days_until_due == 0
        assert status.days_overdue is None

    def test_overdue_flips_the_day_after_due(self):
        due = date(2026, 11, 28)
        assert derive_status(TOTAL, 0, due, date(2026, 11, 28), WINDOW).timing_status == "due_soon"
        assert derive_status(TOTAL, 0, due, date(2026, 11, 29), WINDOW).timing_status == "overdue"

    def test_no_due_date_has_no_day_counts(self):
        status = derive_status(TOTAL, 0, None, TODAY, WINDOW)
        assert status.days_until_due is None and status.days_overdue is None

    def test_zero_window_only_today_is_due_soon(self):
        assert derive_status(TOTAL, 0, TODAY, TODAY, 0).timing_status == "due_soon"
        assert derive_status(TOTAL, 0, days(1), TODAY, 0).timing_status == "not_due"

    @pytest.mark.parametrize(
        ("total", "paid", "window"), [(0, 0, 7), (-1, 0, 7), (TOTAL, -1, 7), (TOTAL, 0, -1)]
    )
    def test_rejects_invalid_inputs(self, total, paid, window):
        with pytest.raises(ValueError):
            derive_status(total, paid, None, TODAY, window)


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("paid", "due", "payment_status", "timing_status", "badge"),
    [case[1:] for case in CASES],
    ids=[case[0] for case in CASES],
)
def test_status_annotations_match_derive_status(paid, due, payment_status, timing_status, badge):
    """The SQL engine must agree with the Python engine on every branch.

    There are no invoice models yet, so the inputs are attached as literal annotations
    to a row of a table that always exists (content types are created by migrate).
    """
    row = (
        ContentType.objects.annotate(
            total_paise=Value(TOTAL, output_field=IntegerField()),
            amount_paid_paise=Value(paid, output_field=IntegerField()),
            due_date=Value(due, output_field=DateField()),
        )
        .annotate(**status_annotations(TODAY, due_soon_cutoff(TODAY, WINDOW)))
        .values(
            "payment_status",
            "timing_status",
            "display_badge",
            "outstanding_paise",
            "overpaid_paise",
        )
        .first()
    )
    assert row is not None, "expected at least one content type row in the test database"
    expected = derive_status(TOTAL, paid, due, TODAY, WINDOW)
    assert row["payment_status"] == expected.payment_status == payment_status
    assert row["timing_status"] == expected.timing_status == timing_status
    assert row["display_badge"] == expected.display_badge == badge
    assert row["outstanding_paise"] == expected.outstanding_paise
    assert row["overpaid_paise"] == expected.overpaid_paise
