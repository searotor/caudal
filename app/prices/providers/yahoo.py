"""Yahoo Finance chart data (unofficial; disabled by default; SPEC 7.2, THREAT_MODEL D-08).

Undocumented JSON endpoints. Yahoo's terms forbid automated collection without permission:
enabling this provider requires the administrator to acknowledge the warning, and the user is
responsible for respecting the terms. Sends only the ISIN or ticker (search) and Yahoo's own
symbol plus a date range (chart).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, ClassVar
from urllib.parse import quote

from app.core.types import InstrumentKind
from app.prices.http import GuardedHttpClient
from app.prices.types import (
    ApiKey,
    ApiKeyPlacement,
    InstrumentRef,
    PriceQuote,
    ProviderAuthError,
    ProviderError,
    SymbolCandidate,
)
from app.prices.validate import (
    check_price,
    clean_currency,
    clean_text,
    from_float32,
    isin_check_digit_ok,
    require_symbol,
    valid_symbol,
    valid_ticker,
)

HOST = "query1.finance.yahoo.com"
MAX_CANDIDATES = 20
CANDIDATES_WITH_PRICE = 3
_MAX_POINTS = 20_000


def _obj(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ProviderError("E_PROVIDER_FORMAT")
    return value


def _list(value: Any) -> list[Any]:
    if not isinstance(value, list):
        raise ProviderError("E_PROVIDER_FORMAT")
    return value


def _epoch(d: date) -> str:
    return str(int(datetime(d.year, d.month, d.day, tzinfo=UTC).timestamp()))


class YahooProvider:
    id: ClassVar[str] = "yahoo"
    official: ClassVar[bool] = False
    kinds: ClassVar[frozenset[InstrumentKind]] = frozenset({"fund", "etf", "etc", "stock"})
    hosts: ClassVar[frozenset[str]] = frozenset({HOST})
    needs_api_key: ClassVar[bool] = False
    api_key_param: ClassVar[ApiKeyPlacement | None] = None
    daily_request_budget: ClassVar[int] = 300
    max_history_days: ClassVar[int | None] = None
    resolve_requests: ClassVar[int] = 4  # requests one resolve() may send (budget)
    checks_currency: ClassVar[bool] = True  # every quote is checked against the instrument

    def __init__(self, http: GuardedHttpClient) -> None:
        self._http = http

    def supports(self, ref: InstrumentRef) -> bool:
        if ref.kind not in self.kinds:
            return False
        by_isin = bool(ref.isin and isin_check_digit_ok(ref.isin))
        return by_isin or bool(ref.ticker and valid_ticker(ref.ticker))

    async def resolve(self, ref: InstrumentRef, key: ApiKey | None) -> Sequence[SymbolCandidate]:
        if ref.ticker and valid_ticker(ref.ticker):
            query = ref.ticker
        elif ref.isin and isin_check_digit_ok(ref.isin):
            query = ref.isin
        else:
            raise ProviderError("E_PROVIDER_PARAM")
        data = _obj(
            await self._http.get(
                self.id,
                HOST,
                "/v1/finance/search",
                {"q": query, "quotesCount": "10", "newsCount": "0", "listsCount": "0"},
            )
        )
        found: list[SymbolCandidate] = []
        for item in _list(data.get("quotes", []))[:MAX_CANDIDATES]:
            if not isinstance(item, dict):
                continue
            symbol = item.get("symbol")
            if not isinstance(symbol, str) or not valid_symbol(symbol):
                continue
            found.append(
                SymbolCandidate(
                    provider_symbol=symbol,
                    name=clean_text(item.get("longname") or item.get("shortname")),
                    exchange=clean_text(item.get("exchDisp") or item.get("exchange")),
                    currency=None,
                    last_price=None,
                )
            )
        # Currency and last price let the administrator check the match (PRE-T4).
        enriched: list[SymbolCandidate] = []
        for i, cand in enumerate(found):
            if i >= CANDIDATES_WITH_PRICE:
                enriched.append(cand)
                continue
            try:
                currency, last = await self._last(cand.provider_symbol)
            except ProviderError as exc:
                if isinstance(exc, ProviderAuthError) or exc.code == "E_PROVIDER_QUOTA":
                    raise  # the run must learn about it: disable or stop for the day
                enriched.append(cand)
                continue
            enriched.append(
                SymbolCandidate(cand.provider_symbol, cand.name, cand.exchange, currency, last)
            )
        return enriched

    async def _chart(self, symbol: str, params: dict[str, str]) -> dict[str, Any]:
        path = "/v8/finance/chart/" + quote(require_symbol(symbol), safe="")
        data = _obj(await self._http.get(self.id, HOST, path, params))
        chart = _obj(data.get("chart"))
        results = _list(chart.get("result"))
        if len(results) != 1:
            raise ProviderError("E_PROVIDER_FORMAT")
        return _obj(results[0])

    @staticmethod
    def _points(result: dict[str, Any]) -> tuple[str | None, list[tuple[date, Decimal]]]:
        meta = _obj(result.get("meta"))
        currency = clean_currency(meta.get("currency"))
        offset = meta.get("gmtoffset", 0)
        if not isinstance(offset, int) or abs(offset) > 14 * 3600:
            raise ProviderError("E_PROVIDER_FORMAT")
        tz = timezone(timedelta(seconds=offset))
        stamps = _list(result.get("timestamp", []))
        quotes = _list(_obj(result.get("indicators")).get("quote"))
        if len(quotes) != 1:
            raise ProviderError("E_PROVIDER_FORMAT")
        closes = _list(_obj(quotes[0]).get("close"))
        if len(stamps) != len(closes) or len(stamps) > _MAX_POINTS:
            raise ProviderError("E_PROVIDER_FORMAT")
        points: list[tuple[date, Decimal]] = []
        for ts, close in zip(stamps, closes, strict=True):
            if not isinstance(ts, int) or isinstance(ts, bool) or not 0 <= ts < 2**33:
                raise ProviderError("E_PROVIDER_FORMAT")
            if close is None:
                continue
            if isinstance(close, bool) or not isinstance(close, int | Decimal):
                raise ProviderError("E_PROVIDER_PRICE")
            points.append((datetime.fromtimestamp(ts, tz).date(), Decimal(close)))
        return currency, points

    async def _last(self, symbol: str) -> tuple[str | None, PriceQuote | None]:
        result = await self._chart(symbol, {"range": "5d", "interval": "1d"})
        currency, points = self._points(result)
        if not points or currency is None:
            return currency, None
        on, raw = points[-1]
        return currency, PriceQuote(on=on, price=check_price(from_float32(raw)), currency=currency)

    async def fetch(
        self, symbol: str, currency: str, start: date, end: date, key: ApiKey | None
    ) -> list[PriceQuote]:
        if start > end:
            raise ProviderError("E_PROVIDER_PARAM")
        result = await self._chart(
            symbol,
            {
                "period1": _epoch(start),
                "period2": _epoch(end + timedelta(days=1)),
                "interval": "1d",
                "includeAdjustedClose": "false",
            },
        )
        got_currency, points = self._points(result)
        if got_currency != currency:
            raise ProviderError("E_PROVIDER_CURRENCY")
        out: dict[date, PriceQuote] = {}
        for on, raw in points:
            if on < start or on > end:
                raise ProviderError("E_PROVIDER_DATE")
            out[on] = PriceQuote(on=on, price=check_price(from_float32(raw)), currency=currency)
        return [out[d] for d in sorted(out)]
