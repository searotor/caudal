"""Start dates of the reporting periods (SPEC 8.4): one definition for charts and pages."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Literal

Period = Literal["1m", "6m", "ytd", "1y", "5y", "all"]

_OFFSETS: dict[str, int] = {"1m": 30, "6m": 182, "1y": 364, "5y": 1825}


def period_start(period: Period, today: date, *, first_activity: date | None = None) -> date:
    """First day of `period`, which runs over [start, today].

    1m: today - 30 days; 6m: today - 182; ytd: 1 January of today's year; 1y: today - 364;
    5y: today - 1 825; all: `first_activity` (or today if there is none).
    """
    if period == "ytd":
        return date(today.year, 1, 1)
    if period == "all":
        return first_activity if first_activity is not None else today
    return today - timedelta(days=_OFFSETS[period])
