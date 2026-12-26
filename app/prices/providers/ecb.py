"""European Central Bank reference exchange rates (official; enabled by default).

https://data-api.ecb.europa.eu, SDMX REST, CSV output. Sends only currency codes and dates.
"""

from __future__ import annotations

from datetime import date
from typing import ClassVar

from app.prices.csvparse import header_index, read_rows
from app.prices.http import GuardedHttpClient
from app.prices.types import FxQuote, ProviderError
from app.prices.validate import CURRENCY_RE, parse_rate_text

HOST = "data-api.ecb.europa.eu"


class EcbProvider:
    id: ClassVar[str] = "ecb"
    official: ClassVar[bool] = True
    hosts: ClassVar[frozenset[str]] = frozenset({HOST})
    daily_request_budget: ClassVar[int] = 10

    def __init__(self, http: GuardedHttpClient) -> None:
        self._http = http

    async def fetch(self, currencies: frozenset[str], start: date, end: date) -> list[FxQuote]:
        wanted = sorted(c for c in currencies if c != "EUR")
        if not wanted:
            return []
        if any(CURRENCY_RE.fullmatch(c) is None for c in wanted) or start > end:
            raise ProviderError("E_PROVIDER_PARAM")
        path = f"/service/data/EXR/D.{'+'.join(wanted)}.EUR.SP00.A"
        params = {
            "startPeriod": start.isoformat(),
            "endPeriod": end.isoformat(),
            "format": "csvdata",
            "detail": "dataonly",  # no attribute columns: years of rates stay far below 5 MiB
        }
        text = await self._http.get(self.id, HOST, path, params, accept="csv")
        if not isinstance(text, str):  # pragma: no cover - accept="csv" returns text
            raise ProviderError("E_PROVIDER_FORMAT")
        rows = read_rows(text)
        if not rows:
            return []
        cols = header_index(
            rows[0], ("CURRENCY", "CURRENCY_DENOM", "TIME_PERIOD", "OBS_VALUE"), "E_PROVIDER_FORMAT"
        )
        out: dict[tuple[str, date], FxQuote] = {}
        for row in rows[1:]:
            if not row:
                continue
            try:
                currency = row[cols["CURRENCY"]]
                denom = row[cols["CURRENCY_DENOM"]]
                on = date.fromisoformat(row[cols["TIME_PERIOD"]])
                raw = row[cols["OBS_VALUE"]]
            except (IndexError, ValueError):
                raise ProviderError("E_PROVIDER_FORMAT") from None
            if denom != "EUR" or currency not in wanted:
                raise ProviderError("E_PROVIDER_CURRENCY")
            if on < start or on > end:
                raise ProviderError("E_PROVIDER_DATE")
            if raw == "":
                continue  # holiday or missing observation
            rate = parse_rate_text(raw)
            out[(currency, on)] = FxQuote(on=on, currency=currency, per_eur=rate)
        return [out[k] for k in sorted(out)]
