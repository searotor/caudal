"""Eurostat, house price index `prc_hpi_q`, 2015 = 100 (official, no key), JSON-stat 2.0.

The whole data set is asked for (all countries and purchase types); a series is one country and
purchase type, with the code `<geo>.<purchase>`.
"""

from __future__ import annotations

import asyncio
import math
import re
from collections.abc import Sequence
from datetime import UTC, date, datetime
from typing import Any, ClassVar, Final

from app.prices.http import GuardedHttpClient
from app.prices.indices import (
    MAX_SERIES_PER_TABLE,
    IndexSeriesData,
    bad_format,
    build_series,
    check_depth,
    index_value,
    period_date,
)

HOST: Final = "ec.europa.eu"
PATH: Final = "/eurostat/api/dissemination/statistics/1.0/data/prc_hpi_q"
PARAMS: Final = {"format": "JSON", "unit": "I15_Q", "lang": "EN"}
DIMENSIONS: Final = ("freq", "purchase", "unit", "geo", "time")
PURCHASES: Final = frozenset({"TOTAL", "DW_NEW", "DW_EXST"})
MAX_CELLS: Final = 2_000_000
_QUARTER: Final = re.compile(r"([0-9]{4})-Q([1-4])")
_POSITION: Final = re.compile(r"[0-9]{1,8}")


def _categories(dimension: Any, name: str, size: int) -> list[str]:
    """Codes of a dimension in the order of their positions."""
    try:
        index = dimension[name]["category"]["index"]
    except (KeyError, TypeError):
        raise bad_format() from None
    if isinstance(index, list):
        codes = list(index)
    elif isinstance(index, dict):
        if not all(isinstance(v, int) for v in index.values()) or sorted(index.values()) != list(
            range(len(index))
        ):
            raise bad_format()
        codes = sorted(index, key=index.__getitem__)
    else:
        raise bad_format()
    if len(codes) != size or not all(isinstance(c, str) for c in codes):
        raise bad_format()
    return codes


def _label(dimension: Any, name: str, code: str) -> str:
    try:
        label = dimension[name]["category"]["label"][code]
    except (KeyError, TypeError):
        return code
    return label if isinstance(label, str) else code


class EurostatHpiProvider:
    id: ClassVar[str] = "eurostat_hpi"
    source: ClassVar[str] = "eurostat"
    hosts: ClassVar[frozenset[str]] = frozenset({HOST})
    official: ClassVar[bool] = True
    daily_request_budget: ClassVar[int] = 4
    max_response_bytes: ClassVar[int] = 16 * 1024 * 1024
    code_pattern: ClassVar[str] = r"[A-Z0-9_]{2,12}\.(TOTAL|DW_NEW|DW_EXST)"

    async def fetch_table(self, http: GuardedHttpClient) -> Sequence[IndexSeriesData]:
        data = await http.get(
            self.id, HOST, PATH, PARAMS, accept="json", max_bytes=self.max_response_bytes
        )
        return await asyncio.to_thread(self._parse, data)

    def _parse(self, data: object) -> Sequence[IndexSeriesData]:
        check_depth(data)
        if not isinstance(data, dict) or data.get("class") != "dataset":
            raise bad_format()
        sizes = data.get("size")
        if (
            data.get("id") != list(DIMENSIONS)
            or not isinstance(sizes, list)
            or len(sizes) != len(DIMENSIONS)
            or not all(isinstance(n, int) and 0 < n <= MAX_CELLS for n in sizes)
            or math.prod(sizes) > MAX_CELLS
        ):
            raise bad_format()
        dimension, raw = data.get("dimension"), data.get("value")
        codes = [
            _categories(dimension, name, size) for name, size in zip(DIMENSIONS, sizes, strict=True)
        ]
        _freq, purchases, _unit, geos, times = codes
        if sizes[0] != 1 or sizes[2] != 1 or len(purchases) * len(geos) > MAX_SERIES_PER_TABLE:
            raise bad_format()
        if isinstance(raw, list):
            cells = {i: v for i, v in enumerate(raw) if v is not None}
        elif isinstance(raw, dict):
            cells = {}
            for key, value in raw.items():
                if _POSITION.fullmatch(key) is None:
                    raise bad_format()
                if value is not None:
                    cells[int(key)] = value
        else:
            raise bad_format()
        if cells and max(cells) >= math.prod(sizes):
            raise bad_format()
        today = datetime.now(UTC).date()
        periods: list[date] = []
        for text in times:
            found = _QUARTER.fullmatch(text)
            if found is None:
                raise bad_format()
            periods.append(period_date(int(found[1]), 3 * int(found[2]) - 2, today))
        out: list[IndexSeriesData] = []
        for p, purchase in enumerate(purchases):
            if purchase not in PURCHASES:
                continue
            for g, geo in enumerate(geos):
                first = (p * len(geos) + g) * len(times)
                points = {
                    on: index_value(cells[first + t])
                    for t, on in enumerate(periods)
                    if first + t in cells
                }
                if points:
                    name = f"{_label(dimension, 'geo', geo)} - "
                    name += _label(dimension, "purchase", purchase)
                    out.append(
                        build_series(
                            f"{geo}.{purchase}", self.code_pattern, name, "quarterly", points
                        )
                    )
        return out
