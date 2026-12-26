"""The household's calendar: the configured time zone and today's date in it."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date, datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session, sessionmaker

from app.db import models as m


def zone(session: Session) -> ZoneInfo:
    """The configured time zone; UTC when unset or unknown."""
    row = session.get(m.Setting, "timezone")
    value = None if row is None else json.loads(row.value)
    name = value if isinstance(value, str) and 0 < len(value) <= 64 else None
    try:
        return ZoneInfo(name) if name else ZoneInfo("UTC")
    except (ZoneInfoNotFoundError, ValueError, OSError):  # e.g. a directory such as "Europe"
        return ZoneInfo("UTC")


def local_today_factory(factory: sessionmaker[Session]) -> Callable[[], date]:
    """Today in the configured time zone, so "one request a day" and "no future price" follow
    the household's calendar, as the daily job does."""

    def today() -> date:
        with factory() as session:
            tz = zone(session)
        return datetime.now(tz).date()

    return today
