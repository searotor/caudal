"""FHFA House Price Index, master file (official, no key), CSV read line by line.

Only the «traditional» index in the purchase-only and all-transactions flavors is kept: with
them `<frequency>.<flavor>.<place_id>` identifies a series. The value is `index_nsa`.
"""

from __future__ import annotations

import asyncio
import csv
import io
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import ClassVar, Final, TextIO

from app.core import csvlimit as _csvlimit  # noqa: F401 - sets the csv limit
from app.prices.http import GuardedHttpClient
from app.prices.indices import (
    MAX_SERIES_PER_TABLE,
    Frequency,
    IndexSeriesData,
    bad_format,
    build_series,
    index_value,
    period_date,
)

HOST: Final = "www.fhfa.gov"
PATH: Final = "/hpi/download/monthly/hpi_master.csv"
COLUMNS: Final = (
    "hpi_type",
    "hpi_flavor",
    "frequency",
    "level",
    "place_name",
    "place_id",
    "yr",
    "period",
    "index_nsa",
)
FLAVORS: Final = frozenset({"purchase-only", "all-transactions"})
MAX_ROWS: Final = 1_000_000
MAX_COLUMNS: Final = 32
MAX_FIELD: Final = 4096
_PLACE: Final = re.compile(r"[A-Za-z0-9_]{1,12}")
_INTEGER: Final = re.compile(r"[0-9]{1,4}")
_NUMBER: Final = re.compile(r"[0-9]{1,12}(\.[0-9]{1,12})?")


def _too_long(row: list[str]) -> bool:
    return any(len(v) > MAX_FIELD for v in row)


def parse_master(stream: TextIO, code_pattern: str, today: date) -> list[IndexSeriesData]:
    points: dict[tuple[Frequency, str, str], dict[date, Decimal]] = {}
    names: dict[tuple[Frequency, str, str], str] = {}
    try:
        reader = csv.reader(stream, strict=True)
        header = next(reader, [])
        if len(header) > MAX_COLUMNS or _too_long(header) or any(c not in header for c in COLUMNS):
            raise bad_format()
        at = [header.index(c) for c in COLUMNS]
        width = len(header)
        for number, row in enumerate(reader):
            if number >= MAX_ROWS:
                raise bad_format()
            if not row:
                continue
            if len(row) != width or _too_long(row):
                raise bad_format()
            kind, flavor, frequency, _level, place, place_id, year, period, value = (
                row[i] for i in at
            )
            if kind != "traditional" or flavor not in FLAVORS or value in ("", "."):
                continue
            freq: Frequency
            if frequency == "monthly":
                freq = "monthly"
            elif frequency == "quarterly":
                freq = "quarterly"
            else:
                continue
            if (
                _PLACE.fullmatch(place_id) is None
                or _INTEGER.fullmatch(year) is None
                or _INTEGER.fullmatch(period) is None
                or _NUMBER.fullmatch(value) is None
            ):
                raise bad_format()
            month = int(period)
            if freq == "quarterly":
                if not 1 <= month <= 4:
                    raise bad_format()
                month = 3 * month - 2
            key = (freq, flavor, place_id)
            series = points.get(key)
            if series is None:
                if len(points) >= MAX_SERIES_PER_TABLE:
                    raise bad_format()
                series = points[key] = {}
                names[key] = f"{place} ({freq}, {flavor})"
            on = period_date(int(year), month, today)
            if on in series:
                raise bad_format()
            series[on] = index_value(Decimal(value))
    except (csv.Error, UnicodeDecodeError):
        raise bad_format() from None
    return [
        build_series(f"{f}.{fl}.{pid}", code_pattern, names[(f, fl, pid)], f, values)
        for (f, fl, pid), values in points.items()
    ]


class FhfaHpiProvider:
    id: ClassVar[str] = "fhfa_hpi"
    source: ClassVar[str] = "fhfa"
    hosts: ClassVar[frozenset[str]] = frozenset({HOST})
    official: ClassVar[bool] = True
    daily_request_budget: ClassVar[int] = 4
    max_response_bytes: ClassVar[int] = 64 * 1024 * 1024
    code_pattern: ClassVar[str] = (
        r"(monthly|quarterly)\.(purchase-only|all-transactions)\.[A-Za-z0-9_]{1,12}"
    )

    async def fetch_table(self, http: GuardedHttpClient) -> Sequence[IndexSeriesData]:
        stream = await http.get(
            self.id,
            HOST,
            PATH,
            {},
            accept="csv",
            max_bytes=self.max_response_bytes,
            stream=True,
        )
        if not isinstance(stream, io.TextIOWrapper):
            raise bad_format()  # pragma: no cover - stream=True returns a text stream
        today = datetime.now(UTC).date()
        return await asyncio.to_thread(parse_master, stream, self.code_pattern, today)
