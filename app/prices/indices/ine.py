"""INE, Indice de Precios de Vivienda, by autonomous community (official, no key).

Table 80270 (quarterly indices, base of the current series). SPEC 7.6 first named table 76201,
which the INE service answers with a 404 (checked on 2026-12-22). The response also carries
rates of change: only the series of index figures are kept.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import ClassVar, Final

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

HOST: Final = "servicios.ine.es"
PATH: Final = "/wstempus/js/ES/DATOS_TABLA/80270"
PARAMS: Final = {"nult": "120"}
INDEX_UNIT: Final = 133  # FK_Unidad of index figures (135 = rates of change)
_QUARTER_MONTH: Final = {19: 1, 20: 4, 21: 7, 22: 10}  # FK_Periodo -> first month


class IneHpiProvider:
    id: ClassVar[str] = "ine_hpi"
    source: ClassVar[str] = "ine"
    hosts: ClassVar[frozenset[str]] = frozenset({HOST})
    official: ClassVar[bool] = True
    daily_request_budget: ClassVar[int] = 4
    max_response_bytes: ClassVar[int] = 16 * 1024 * 1024
    code_pattern: ClassVar[str] = r"[A-Z0-9]{1,20}"

    async def fetch_table(self, http: GuardedHttpClient) -> Sequence[IndexSeriesData]:
        data = await http.get(
            self.id, HOST, PATH, PARAMS, accept="json", max_bytes=self.max_response_bytes
        )
        return await asyncio.to_thread(self._parse, data)

    def _parse(self, data: object) -> Sequence[IndexSeriesData]:
        check_depth(data)
        if not isinstance(data, list) or len(data) > MAX_SERIES_PER_TABLE:
            raise bad_format()
        today = datetime.now(UTC).date()
        out: dict[str, IndexSeriesData] = {}
        for entry in data:
            if not isinstance(entry, dict):
                raise bad_format()
            if entry.get("FK_Unidad") != INDEX_UNIT:
                continue
            code, rows = entry.get("COD"), entry.get("Data")
            if not isinstance(code, str) or not isinstance(rows, list) or code in out:
                raise bad_format()
            values: dict[date, Decimal] = {}
            for row in rows:
                if not isinstance(row, dict):
                    raise bad_format()
                value, year = row.get("Valor"), row.get("Anyo")
                period = row.get("FK_Periodo")
                if value is None or row.get("Secreto") is True:
                    continue
                if not isinstance(year, int) or not isinstance(period, int):
                    raise bad_format()
                month = _QUARTER_MONTH.get(period)
                if month is None:
                    raise bad_format()
                on = period_date(year, month, today)
                if on in values:
                    raise bad_format()
                values[on] = index_value(value)
            if values:
                name = entry.get("Nombre")
                if isinstance(name, str):
                    name = name.strip().rstrip(".")
                out[code] = build_series(code, self.code_pattern, name, "quarterly", values)
        return list(out.values())
