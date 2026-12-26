"""Synthetic provider responses in each provider's format (no network; invented data only).

`FakeMarket` answers like Yahoo (search, chart), EODHD (search, eod) and the ECB (SDMX CSV) from
price and rate series held in memory, and records every request it receives.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import unquote

import httpx

from app.prices.http import GuardedHttpClient
from app.prices.registry import allowed_hosts


async def no_sleep(_seconds: float) -> None:
    return None


@dataclass
class Series:
    currency: str
    prices: dict[date, Decimal]
    name: str = "Invented instrument"
    isin: str | None = None
    ticker: str | None = None


@dataclass
class FakeMarket:
    yahoo: dict[str, Series] = field(default_factory=dict)  # yahoo symbol -> series
    eodhd: dict[str, Series] = field(default_factory=dict)  # eodhd symbol -> series
    fx: dict[str, dict[date, Decimal]] = field(default_factory=dict)  # currency -> per_eur
    requests: list[httpx.Request] = field(default_factory=list)
    override: Callable[[httpx.Request], httpx.Response | None] | None = None
    today: date = date(2025, 12, 31)

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def client(self, **kw: object) -> GuardedHttpClient:
        return GuardedHttpClient(
            allowed_hosts(),
            transport=self.transport(),
            sleep=no_sleep,
            pause=(0, 0),
            **kw,  # type: ignore[arg-type]
        )

    def count(self, host: str | None = None) -> int:
        return sum(1 for r in self.requests if host is None or r.url.host == host)

    # ------------------------------------------------------------------ dispatch

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.override is not None:
            forced = self.override(request)
            if forced is not None:
                return forced
        host, path = request.url.host, request.url.path
        if host == "query1.finance.yahoo.com":
            if path == "/v1/finance/search":
                return self._yahoo_search(request)
            if path.startswith("/v8/finance/chart/"):
                return self._yahoo_chart(request, unquote(path.rsplit("/", 1)[1]))
        if host == "eodhd.com":
            if path.startswith("/api/search/"):
                return self._eodhd_search(unquote(path.rsplit("/", 1)[1]))
            if path.startswith("/api/eod/"):
                return self._eodhd_eod(request, unquote(path.rsplit("/", 1)[1]))
        if host == "data-api.ecb.europa.eu":
            return self._ecb(request)
        return httpx.Response(404)

    # ------------------------------------------------------------------ yahoo

    def _yahoo_search(self, request: httpx.Request) -> httpx.Response:
        q = request.url.params["q"]
        quotes = [
            {"symbol": sym, "longname": s.name, "exchDisp": "Demo", "quoteType": "MUTUALFUND"}
            for sym, s in self.yahoo.items()
            if q in (s.isin, s.ticker, sym)
        ]
        return httpx.Response(200, json={"quotes": quotes, "news": []})

    def _yahoo_chart(self, request: httpx.Request, symbol: str) -> httpx.Response:
        s = self.yahoo.get(symbol)
        if s is None:
            return httpx.Response(404, json={"chart": {"result": None}})
        params = request.url.params
        if "range" in params:
            days = sorted(s.prices)[-5:]
        else:
            p1 = datetime.fromtimestamp(int(params["period1"]), UTC).date()
            p2 = datetime.fromtimestamp(int(params["period2"]), UTC).date()
            days = [d for d in sorted(s.prices) if p1 <= d < p2]
        body = {
            "chart": {
                "result": [
                    {
                        "meta": {"currency": s.currency, "symbol": symbol, "gmtoffset": 3600},
                        "timestamp": [
                            int(datetime(d.year, d.month, d.day, 8, tzinfo=UTC).timestamp())
                            for d in days
                        ],
                        "indicators": {
                            "quote": [{"close": ["@" + str(s.prices[d]) for d in days]}]
                        },
                    }
                ],
                "error": None,
            }
        }
        return _json_numbers(body)

    # ------------------------------------------------------------------ eodhd

    def _eodhd_search(self, query: str) -> httpx.Response:
        out = []
        for sym, s in self.eodhd.items():
            if query in (s.isin, s.ticker):
                code, exchange = sym.rsplit(".", 1)
                last = max(s.prices)
                out.append(
                    {
                        "Code": code,
                        "Exchange": exchange,
                        "Name": s.name,
                        "Currency": s.currency,
                        "ISIN": s.isin,
                        "previousClose": "@" + str(s.prices[last]),
                        "previousCloseDate": last.isoformat(),
                    }
                )
        return _json_numbers(out)

    def _eodhd_eod(self, request: httpx.Request, symbol: str) -> httpx.Response:
        s = self.eodhd.get(symbol)
        if s is None:
            return httpx.Response(404)
        p = request.url.params
        start, end = date.fromisoformat(p["from"]), date.fromisoformat(p["to"])
        rows = [
            {"date": d.isoformat(), "close": "@" + str(v), "volume": 0}
            for d, v in sorted(s.prices.items())
            if start <= d <= end
        ]
        return _json_numbers(rows)

    # ------------------------------------------------------------------ ecb

    def _ecb(self, request: httpx.Request) -> httpx.Response:
        key = request.url.path.rsplit("/", 1)[1]  # D.USD+GBP.EUR.SP00.A
        currencies = key.split(".")[1].split("+")
        p = request.url.params
        start, end = date.fromisoformat(p["startPeriod"]), date.fromisoformat(p["endPeriod"])
        lines = ["KEY,FREQ,CURRENCY,CURRENCY_DENOM,EXR_TYPE,EXR_SUFFIX,TIME_PERIOD,OBS_VALUE"]
        for c in currencies:
            for d, v in sorted(self.fx.get(c, {}).items()):
                if start <= d <= end:
                    lines.append(f"EXR.D.{c}.EUR.SP00.A,D,{c},EUR,SP00,A,{d.isoformat()},{v}")
        return httpx.Response(200, text="\n".join(lines) + "\n")


def _json_numbers(body: object) -> httpx.Response:
    """JSON where strings "@<token>" become bare tokens (exact decimals; or NaN, 1e5 in tests)."""
    text = re.sub(r'"@([^"]*)"', r"\1", json.dumps(body))
    return httpx.Response(200, text=text, headers={"content-type": "application/json"})


def weekdays(start: date, end: date) -> list[date]:
    out = []
    d = start
    while d <= end:
        if d.weekday() < 5:
            out.append(d)
        d += timedelta(days=1)
    return out
