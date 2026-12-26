"""EOD Historical Data (official REST API with the user's own key; disabled by default).

https://eodhd.com/financial-apis/ — European funds are listed as `<ISIN>.EUFUND`. The terms allow
private, non-commercial use of the data by the key's owner. The key goes in the `api_token`
query parameter (the API does not accept it in a header): `GuardedHttpClient` redacts it.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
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
    ProviderError,
    SymbolCandidate,
)
from app.prices.validate import (
    check_price,
    clean_currency,
    clean_text,
    isin_check_digit_ok,
    require_symbol,
    valid_symbol,
    valid_ticker,
)

HOST = "eodhd.com"
MAX_CANDIDATES = 20
_MAX_POINTS = 20_000


class EodhdProvider:
    id: ClassVar[str] = "eodhd"
    official: ClassVar[bool] = True
    kinds: ClassVar[frozenset[InstrumentKind]] = frozenset({"fund", "etf", "etc", "stock"})
    hosts: ClassVar[frozenset[str]] = frozenset({HOST})
    needs_api_key: ClassVar[bool] = True
    api_key_param: ClassVar[ApiKeyPlacement | None] = ("query", "api_token")
    daily_request_budget: ClassVar[int] = 300
    max_history_days: ClassVar[int | None] = None
    resolve_requests: ClassVar[int] = 1  # requests one resolve() may send (budget)
    checks_currency: ClassVar[bool] = False  # every quote is checked against the instrument

    def __init__(self, http: GuardedHttpClient) -> None:
        self._http = http

    def supports(self, ref: InstrumentRef) -> bool:
        if ref.kind not in self.kinds:
            return False
        by_isin = bool(ref.isin and isin_check_digit_ok(ref.isin))
        return by_isin or bool(ref.ticker and valid_ticker(ref.ticker))

    @staticmethod
    def _secret(key: ApiKey | None) -> tuple[Any, str, ApiKey]:
        if key is None:
            raise ProviderError("E_PROVIDER_NO_KEY")
        return ("query", "api_token", key)

    async def resolve(self, ref: InstrumentRef, key: ApiKey | None) -> Sequence[SymbolCandidate]:
        if ref.isin and isin_check_digit_ok(ref.isin):
            query = ref.isin
        elif ref.ticker and valid_ticker(ref.ticker):
            query = ref.ticker
        else:
            raise ProviderError("E_PROVIDER_PARAM")
        data = await self._http.get(
            self.id,
            HOST,
            "/api/search/" + quote(query, safe=""),
            {"limit": str(MAX_CANDIDATES), "fmt": "json"},
            secret=self._secret(key),
        )
        if not isinstance(data, list):
            raise ProviderError("E_PROVIDER_FORMAT")
        out: list[SymbolCandidate] = []
        for item in data[:MAX_CANDIDATES]:
            if not isinstance(item, dict):
                continue
            code, exchange = item.get("Code"), item.get("Exchange")
            if not isinstance(code, str) or not isinstance(exchange, str):
                continue
            symbol = f"{code}.{exchange}"
            if not valid_symbol(symbol):
                continue
            currency = clean_currency(item.get("Currency"))
            last: PriceQuote | None = None
            close, close_on = item.get("previousClose"), item.get("previousCloseDate")
            if currency and isinstance(close, Decimal | int) and isinstance(close_on, str):
                try:
                    last = PriceQuote(
                        on=date.fromisoformat(close_on),
                        price=check_price(Decimal(close)),
                        currency=currency,
                    )
                except (ValueError, ProviderError):
                    last = None
            out.append(
                SymbolCandidate(
                    provider_symbol=symbol,
                    name=clean_text(item.get("Name")),
                    exchange=clean_text(exchange),
                    currency=currency,
                    last_price=last,
                )
            )
        return out

    async def fetch(
        self, symbol: str, currency: str, start: date, end: date, key: ApiKey | None
    ) -> list[PriceQuote]:
        # The EOD endpoint does not repeat the currency: it was checked when the administrator
        # confirmed the source (SymbolCandidate.currency) and the source is tied to it.
        if start > end:
            raise ProviderError("E_PROVIDER_PARAM")
        data = await self._http.get(
            self.id,
            HOST,
            "/api/eod/" + quote(require_symbol(symbol), safe=""),
            {"from": start.isoformat(), "to": end.isoformat(), "period": "d", "fmt": "json"},
            secret=self._secret(key),
        )
        if not isinstance(data, list) or len(data) > _MAX_POINTS:
            raise ProviderError("E_PROVIDER_FORMAT")
        out: dict[date, PriceQuote] = {}
        for item in data:
            if not isinstance(item, dict):
                raise ProviderError("E_PROVIDER_FORMAT")
            raw_on, close = item.get("date"), item.get("close")
            if not isinstance(raw_on, str):
                raise ProviderError("E_PROVIDER_FORMAT")
            try:
                on = date.fromisoformat(raw_on)
            except ValueError:
                raise ProviderError("E_PROVIDER_FORMAT") from None
            if on < start or on > end:
                raise ProviderError("E_PROVIDER_DATE")
            if close is None:
                continue
            if isinstance(close, bool) or not isinstance(close, Decimal | int):
                raise ProviderError("E_PROVIDER_PRICE")
            out[on] = PriceQuote(on=on, price=check_price(Decimal(close)), currency=currency)
        return [out[d] for d in sorted(out)]
