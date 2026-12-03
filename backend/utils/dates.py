"""Timezone-aware date helpers. "Today" is always the workspace's today, never UTC's."""

from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def today_in_tz(timezone_str: str, now: datetime | None = None) -> date:
    """Return the current calendar date in the given IANA timezone (e.g. "Asia/Kolkata").

    `now` is for tests: an aware datetime to treat as the current instant.
    Raises ValueError for an unknown timezone or a naive `now`.
    """
    try:
        tz = ZoneInfo(timezone_str)
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError(f"Unknown timezone: {timezone_str!r}") from None
    if now is None:
        now = datetime.now(UTC)
    elif now.tzinfo is None:
        raise ValueError("`now` must be timezone-aware.")
    return now.astimezone(tz).date()


def days_between(d1: date, d2: date) -> int:
    """Whole days from d1 to d2 (positive when d2 is later, negative when earlier)."""
    return (d2 - d1).days
