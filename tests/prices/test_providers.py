"""Provider response parsing and rejection of manipulated responses (criteria 2.4, 2.4b)."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal

import httpx
import pytest

from app.prices.providers.ecb import EcbProvider
from app.prices.providers.eodhd import EodhdProvider
from app.prices.providers.yahoo import YahooProvider
from app.prices.types import ApiKey, InstrumentRef, ProviderError
from tests.prices.fakes import FakeMarket, Series, _json_numbers, weekdays

D = Decimal
START, END = date(2025, 12, 1), date(2025, 12, 12)
SERIES = {d: D("10.5") + D(i) / 100 for i, d in enumerate(weekdays(START, END))}
KEY = ApiKey("test-key-0123456789")


def market() -> FakeMarket:
    return FakeMarket(
        yahoo={"QZETF1.DE": Series("EUR", dict(SERIES), isin="QZFIC0000113", ticker="QZETF1")},
        eodhd={"QZFIC0000014.EUFUND": Series("EUR", dict(SERIES), isin="QZFIC0000014")},
        fx={"USD": {d: D("1.08") for d in weekdays(START, END)}},
    )


def run(coro):  # type: ignore[no-untyped-def]
    return asyncio.run(coro)


def test_yahoo_fetch_and_resolve() -> None:
    mk = market()
    y = YahooProvider(mk.client())
    quotes = run(y.fetch("QZETF1.DE", "EUR", START, END, None))
    assert [q.on for q in quotes] == sorted(SERIES)
    assert all(q.price == SERIES[q.on] for q in quotes)
    ref = InstrumentRef(
        isin="QZFIC0000113", ticker=None, exchange_mic=None, currency="EUR", kind="etf"
    )
    cands = run(y.resolve(ref, None))
    assert [c.provider_symbol for c in cands] == ["QZETF1.DE"]
    assert cands[0].currency == "EUR"
    assert cands[0].last_price is not None
    # resolve sends only the identifier
    search = next(r for r in mk.requests if r.url.path == "/v1/finance/search")
    assert search.url.params["q"] == "QZFIC0000113"


def test_eodhd_fetch_and_resolve_send_key_only_as_declared() -> None:
    mk = market()
    e = EodhdProvider(mk.client())
    ref = InstrumentRef(
        isin="QZFIC0000014", ticker=None, exchange_mic=None, currency="EUR", kind="fund"
    )
    cands = run(e.resolve(ref, KEY))
    assert [c.provider_symbol for c in cands] == ["QZFIC0000014.EUFUND"]
    assert cands[0].currency == "EUR"
    quotes = run(e.fetch("QZFIC0000014.EUFUND", "EUR", START, END, KEY))
    assert len(quotes) == len(SERIES)
    for r in mk.requests:
        assert r.url.params["api_token"] == KEY.reveal()
        assert KEY.reveal() not in r.url.path
    with pytest.raises(ProviderError):
        run(e.fetch("QZFIC0000014.EUFUND", "EUR", START, END, None))


def test_ecb_fetch() -> None:
    quotes = run(EcbProvider(market().client()).fetch(frozenset({"USD", "EUR"}), START, END))
    assert {q.currency for q in quotes} == {"USD"}
    assert all(q.per_eur == D("1.08") for q in quotes)


def _yahoo_body(closes: list[str], currency: str = "EUR", day: date = START) -> httpx.Response:
    import calendar

    ts = calendar.timegm(day.timetuple()) + 8 * 3600
    return _json_numbers(
        {
            "chart": {
                "result": [
                    {
                        "meta": {"currency": currency, "gmtoffset": 3600},
                        "timestamp": [ts + i * 86400 for i in range(len(closes))],
                        "indicators": {"quote": [{"close": ["@" + c for c in closes]}]},
                    }
                ]
            }
        }
    )


@pytest.mark.parametrize(
    ("closes", "currency", "day", "code"),
    [
        (["0"], "EUR", START, "E_PROVIDER_PRICE"),
        (["-3.5"], "EUR", START, "E_PROVIDER_PRICE"),
        (["NaN"], "EUR", START, "E_PROVIDER_NUMBER"),
        (["1e3"], "EUR", START, "E_PROVIDER_NUMBER"),
        (["10.5"], "USD", START, "E_PROVIDER_CURRENCY"),
        (["10.5"], "EUR", date(2025, 11, 3), "E_PROVIDER_DATE"),
        (["10.5"], "EUR", date(2026, 1, 5), "E_PROVIDER_DATE"),
        (['"10.5"'], "EUR", START, "E_PROVIDER_FORMAT"),
    ],
)
def test_yahoo_manipulated_responses_are_rejected(
    closes: list[str], currency: str, day: date, code: str
) -> None:
    mk = market()
    mk.override = lambda _req: _yahoo_body(closes, currency, day)
    with pytest.raises(ProviderError) as e:
        run(YahooProvider(mk.client()).fetch("QZETF1.DE", "EUR", START, END, None))
    assert e.value.code == code


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ('[{"date": "2025-12-01", "close": 0}]', "E_PROVIDER_PRICE"),
        ('[{"date": "2025-12-01", "close": NaN}]', "E_PROVIDER_NUMBER"),
        ('[{"date": "2025-12-01", "close": 2E2}]', "E_PROVIDER_NUMBER"),
        ('[{"date": "2030-01-01", "close": 1.5}]', "E_PROVIDER_DATE"),
        ('{"date": "2025-12-01"}', "E_PROVIDER_FORMAT"),
        ("<html>", "E_PROVIDER_FORMAT"),
    ],
)
def test_eodhd_manipulated_responses_are_rejected(body: str, code: str) -> None:
    mk = market()
    mk.override = lambda _req: httpx.Response(200, text=body)
    with pytest.raises(ProviderError) as e:
        run(EodhdProvider(mk.client()).fetch("QZFIC0000014.EUFUND", "EUR", START, END, KEY))
    assert e.value.code == code


@pytest.mark.parametrize(
    "body",
    [
        "KEY,CURRENCY,CURRENCY_DENOM,TIME_PERIOD,OBS_VALUE\nx,USD,USD,2025-12-01,1.1\n",
        "KEY,CURRENCY,CURRENCY_DENOM,TIME_PERIOD,OBS_VALUE\nx,USD,EUR,2024-01-01,1.1\n",
        "KEY,CURRENCY,CURRENCY_DENOM,TIME_PERIOD,OBS_VALUE\nx,USD,EUR,2025-12-01,-1\n",
        "KEY,CURRENCY,CURRENCY_DENOM,TIME_PERIOD,OBS_VALUE\nx,USD,EUR,2025-12-01,1e1\n",
        "KEY,TIME_PERIOD\n",
    ],
)
def test_ecb_manipulated_responses_are_rejected(body: str) -> None:
    mk = market()
    mk.override = lambda _req: httpx.Response(200, text=body)
    with pytest.raises(ProviderError):
        run(EcbProvider(mk.client()).fetch(frozenset({"USD"}), START, END))


def test_hostile_candidate_text_is_cleaned() -> None:
    mk = market()
    hostile = "<script>alert(1)</script>\u202e" + "x" * 300
    mk.override = lambda req: (
        httpx.Response(
            200,
            json={
                "quotes": [
                    {"symbol": "QZ1", "longname": hostile, "exchDisp": "\x00X"},
                    {"symbol": "../../etc", "longname": "bad"},
                    {"symbol": "https://evil.test/x", "longname": "bad"},
                ]
            },
        )
        if req.url.path == "/v1/finance/search"
        else httpx.Response(404)
    )
    ref = InstrumentRef(isin=None, ticker="QZ1", exchange_mic=None, currency="EUR", kind="stock")
    cands = run(YahooProvider(mk.client()).resolve(ref, None))
    assert [c.provider_symbol for c in cands] == ["QZ1"]
    assert cands[0].name is not None
    assert len(cands[0].name) <= 120
    assert "\u202e" not in cands[0].name


def test_invalid_identifiers_generate_no_request() -> None:
    mk = market()
    y = YahooProvider(mk.client())
    bad = InstrumentRef(
        isin="QZFIC0000015", ticker="bad ticker", exchange_mic=None, currency="EUR", kind="stock"
    )
    assert not y.supports(bad)
    with pytest.raises(ProviderError):
        run(y.resolve(bad, None))
    with pytest.raises(ProviderError):
        run(y.fetch("../x", "EUR", START, END, None))
    assert mk.requests == []
