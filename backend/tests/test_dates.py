from datetime import UTC, date, datetime

import pytest

from utils.dates import days_between, today_in_tz


class TestTodayInTz:
    def test_returns_a_date(self):
        result = today_in_tz("Asia/Kolkata")
        assert isinstance(result, date) and not isinstance(result, datetime)

    def test_ist_rolls_over_at_1830_utc(self):
        # IST is UTC+5:30, so the date changes at 18:30 UTC.
        before = datetime(2026, 11, 28, 18, 29, 59, tzinfo=UTC)
        after = datetime(2026, 11, 28, 18, 30, 0, tzinfo=UTC)
        assert today_in_tz("Asia/Kolkata", now=before) == date(2026, 11, 28)
        assert today_in_tz("Asia/Kolkata", now=after) == date(2026, 11, 29)

    def test_differs_from_utc_near_midnight(self):
        now = datetime(2026, 11, 28, 20, 0, tzinfo=UTC)
        assert today_in_tz("UTC", now=now) == date(2026, 11, 28)
        assert today_in_tz("Asia/Kolkata", now=now) == date(2026, 11, 29)
        assert today_in_tz("America/Los_Angeles", now=now) == date(2026, 11, 28)

    def test_behind_utc(self):
        now = datetime(2026, 11, 29, 3, 0, tzinfo=UTC)
        assert today_in_tz("America/New_York", now=now) == date(2026, 11, 28)

    @pytest.mark.parametrize("tz", ["Not/AZone", "", "../etc/passwd"])
    def test_rejects_unknown_timezone(self, tz):
        with pytest.raises(ValueError):
            today_in_tz(tz)

    def test_rejects_naive_now(self):
        with pytest.raises(ValueError):
            today_in_tz("UTC", now=datetime(2026, 1, 1))


class TestDaysBetween:
    @pytest.mark.parametrize(
        ("d1", "d2", "expected"),
        [
            (date(2026, 1, 1), date(2026, 1, 1), 0),
            (date(2026, 1, 1), date(2026, 1, 8), 7),
            (date(2026, 1, 8), date(2026, 1, 1), -7),
            (date(2026, 2, 28), date(2026, 3, 1), 1),  # non-leap year
            (date(2028, 2, 28), date(2028, 3, 1), 2),  # leap year
            (date(2025, 12, 31), date(2026, 1, 1), 1),
        ],
    )
    def test_days(self, d1, d2, expected):
        assert days_between(d1, d2) == expected
