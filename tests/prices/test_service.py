"""Price service rules (SPEC 7.2, 7.5; criteria 1b, 1c, 1d, 1f, 1g, 2, 3, 4, 5)."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from datetime import date
from decimal import Decimal

import httpx
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import SYSTEM_ACTOR, Actor, MovementType, Role
from app.db import models as m
from app.prices import settings as cfg
from app.prices.service import ServiceError, SqlPriceService
from tests.prices.fakes import FakeMarket, Series, weekdays

D = Decimal
ADMIN = SYSTEM_ACTOR
VIEWER = Actor(kind="user", id="7", role=Role.VIEWER)
TODAY = date(2025, 12, 31)
FIRST = date(2025, 11, 3)
DAYS = weekdays(FIRST, TODAY)
SERIES = {d: D("20") + D(i) / 50 for i, d in enumerate(DAYS)}
ISIN_FUND = "QZFIC0000014"
ISIN_ETF = "QZFIC0000113"


class Keys:
    def get(self, provider: str):  # type: ignore[no-untyped-def]
        from app.prices.types import ApiKey

        return ApiKey("test-key-0123456789") if provider == "eodhd" else None


def market(series: dict[date, Decimal] = SERIES) -> FakeMarket:
    return FakeMarket(
        yahoo={
            "QZETF1.DE": Series("EUR", dict(series), isin=ISIN_ETF),
            "QZFUND.F": Series("EUR", dict(series), isin=ISIN_FUND),
        },
        eodhd={
            "QZFIC0000014.EUFUND": Series("EUR", dict(series), isin=ISIN_FUND),
            "QZFIC0000113.XETRA": Series("EUR", dict(series), isin=ISIN_ETF),
        },
        fx={"USD": {d: D("1.1") for d in DAYS}},
    )


def seed(
    factory: sessionmaker[Session], *, held: bool = True, watch: bool = False
) -> dict[str, int]:
    with factory.begin() as s:
        inst = m.Institution(name="Invented Broker")
        s.add(inst)
        s.flush()
        acc = m.Account(
            institution_id=inst.id,
            name="Demo",
            type=m.AccountType.BROKERAGE,
            currency="EUR",
            cash_tracking=True,
            counts_as_liquidity=False,
        )
        fund = m.Instrument(
            isin=ISIN_FUND, name="Invented fund", kind="fund", asset_class="equity", currency="EUR"
        )
        etf = m.Instrument(
            isin=ISIN_ETF,
            name="Invented ETF",
            kind="etf",
            asset_class="equity",
            currency="EUR",
            watch=watch,
        )
        s.add_all([acc, fund, etf])
        s.flush()
        s.add(
            m.Movement(
                account_id=acc.id,
                type=MovementType.CONTRIBUTION,
                trade_date=FIRST,
                amount=D("1000"),
                currency="EUR",
                origin=m.MovementOrigin.MANUAL,
            )
        )
        if held:
            s.add(
                m.Movement(
                    account_id=acc.id,
                    instrument_id=fund.id,
                    type=MovementType.BUY,
                    trade_date=FIRST,
                    units=D("10"),
                    amount=D("-200"),
                    currency="EUR",
                    origin=m.MovementOrigin.MANUAL,
                )
            )
        return {"account": acc.id, "fund": fund.id, "etf": etf.id}


def service(factory: sessionmaker[Session], mk: FakeMarket) -> SqlPriceService:
    return SqlPriceService(factory, mk.client(), Keys(), today=lambda: TODAY)


def enable(factory: sessionmaker[Session], *ids: str) -> None:
    with factory.begin() as s:
        for i in ids:
            cfg.enable_provider(s, i, ADMIN, acknowledged=True)


def confirm(  # type: ignore[no-untyped-def]
    svc: SqlPriceService, ins: int, provider: str, symbol: str, priority: int, actor=ADMIN
) -> None:
    """Confirm as if `resolve_source` had just offered this symbol in the instrument's currency."""
    svc._candidates[(ins, provider)] = (time.monotonic(), {symbol: "EUR"})
    svc.confirm_source(ins, provider, symbol, priority, actor)


def run(coro):  # type: ignore[no-untyped-def]
    return asyncio.run(coro)


def prices(factory: sessionmaker[Session], instrument_id: int) -> dict[date, m.Price]:
    with factory() as s:
        return {
            p.on_date: p
            for p in s.scalars(select(m.Price).where(m.Price.instrument_id == instrument_id))
        }


# ---------------------------------------------------------------------- activation (1f)


def test_only_ecb_is_enabled_after_install(factory: sessionmaker[Session]) -> None:
    with factory() as s:
        assert cfg.enabled_providers(s) == frozenset({"ecb"})


def test_unofficial_provider_needs_acknowledgement(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        with pytest.raises(cfg.SettingError) as e:
            cfg.enable_provider(s, "yahoo", ADMIN)
        assert e.value.code == "E_PROVIDER_ACK_REQUIRED"
        cfg.enable_provider(s, "eodhd", ADMIN)  # official: no acknowledgement needed
        cfg.enable_provider(s, "yahoo", ADMIN, acknowledged=True)
        assert cfg.enabled_providers(s) == frozenset({"ecb", "eodhd", "yahoo"})
        with pytest.raises(PermissionError):
            cfg.enable_provider(s, "yahoo", VIEWER, acknowledged=True)


# ---------------------------------------------------------------------- resolution (1b)


def test_resolve_asks_only_that_provider_and_never_auto_confirms(
    factory: sessionmaker[Session],
) -> None:
    ids = seed(factory)
    enable(factory, "eodhd", "yahoo")
    mk = market()
    svc = service(factory, mk)
    cands = run(svc.resolve_source(ids["fund"], "eodhd", ADMIN))
    assert [c.provider_symbol for c in cands] == ["QZFIC0000014.EUFUND"]  # a single match...
    assert {r.url.host for r in mk.requests} == {"eodhd.com"}
    with factory() as s:
        assert s.scalar(select(func.count()).select_from(m.InstrumentPriceSource)) == 0
    svc.set_source(ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    run(svc.refresh(TODAY))
    assert prices(factory, ids["fund"]) == {}  # ...is never used before confirmation
    assert mk.count("eodhd.com") == 1  # only the resolve request


def test_changing_the_symbol_unconfirms_the_source(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    svc = service(factory, market())
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    svc.set_source(ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    with factory() as s:
        assert s.get(m.InstrumentPriceSource, (ids["fund"], "eodhd")).confirmed_at is not None  # type: ignore[union-attr]
    svc.set_source(ids["fund"], "eodhd", "OTHER.EUFUND", 1, ADMIN)
    with factory() as s:
        src = s.get(m.InstrumentPriceSource, (ids["fund"], "eodhd"))
        assert src is not None
        assert src.confirmed_at is None


@settings(max_examples=200, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.text(max_size=50))
def test_invalid_symbols_are_rejected(factory: sessionmaker[Session], symbol: str) -> None:
    import re

    with factory.begin() as s:
        if s.get(m.Instrument, 1) is None:
            s.add(
                m.Instrument(
                    isin=ISIN_FUND, name="F", kind="fund", asset_class="equity", currency="EUR"
                )
            )
    svc = service(factory, market())
    ok = re.fullmatch(r"[A-Za-z0-9._-]{1,40}", symbol) is not None
    if ok:
        svc.set_source(1, "eodhd", symbol, 1, ADMIN)
    else:
        with pytest.raises(ServiceError):
            svc.set_source(1, "eodhd", symbol, 1, ADMIN)


def test_first_price_far_from_last_known_needs_review(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    svc = service(factory, market({d: v * 2 for d, v in SERIES.items()}))
    svc.set_manual(ids["fund"], date(2025, 10, 31), D("20"), ADMIN)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    report = run(svc.refresh(TODAY))
    got = prices(factory, ids["fund"])
    assert all(p.needs_review for d, p in got.items() if d >= FIRST)
    assert report.flagged_for_review == len(DAYS)


# ---------------------------------------------------------------------- fallback (1c)


def _two_sources(svc: SqlPriceService, etf: int, *, fb: bool) -> None:
    confirm(svc, etf, "yahoo", "QZETF1.DE", 1, ADMIN)
    if fb:
        confirm(svc, etf, "eodhd", "QZFIC0000113.XETRA", 2, ADMIN)


def test_primary_failure_without_fallback_queries_nobody_else(
    factory: sessionmaker[Session],
) -> None:
    ids = seed(factory, watch=True)
    enable(factory, "eodhd", "yahoo")
    mk = market()
    mk.override = lambda r: httpx.Response(503) if r.url.host != "eodhd.com" else None
    svc = service(factory, mk)
    _two_sources(svc, ids["etf"], fb=False)
    report = run(svc.refresh(TODAY))
    assert mk.count("eodhd.com") == 0
    assert report.failures["yahoo"] == "E_PROVIDER_HTTP"
    assert report.fallbacks == 0


def test_fallback_covers_exactly_the_missing_dates(factory: sessionmaker[Session]) -> None:
    ids = seed(factory, watch=True)
    enable(factory, "eodhd", "yahoo")
    gaps = set(DAYS[5:9])
    mk = market()
    mk.yahoo["QZETF1.DE"].prices = {d: v for d, v in SERIES.items() if d not in gaps}
    mk.eodhd["QZFIC0000113.XETRA"].prices = {d: v + D("0.5") for d, v in SERIES.items()}
    svc = service(factory, mk)
    _two_sources(svc, ids["etf"], fb=True)
    report = run(svc.refresh(TODAY))
    got = prices(factory, ids["etf"])
    assert report.fallbacks == len(gaps)
    assert {d for d, p in got.items() if p.provider == "eodhd"} == gaps
    assert all(p.price == SERIES[d] for d, p in got.items() if d not in gaps)  # never replaced


def test_lower_priority_source_never_replaces_a_higher_one(
    factory: sessionmaker[Session],
) -> None:
    from app.db.models import PriceSourceKind
    from app.prices.store import write_price

    ids = seed(factory)
    svc = service(factory, market())
    _two_sources(svc, ids["etf"], fb=True)
    with factory.begin() as s:
        ins = s.get(m.Instrument, ids["etf"])
        assert ins is not None
        write_price(
            s, ins, FIRST, D("20"), source=PriceSourceKind.PROVIDER, provider="yahoo", priority=1
        )
        r = write_price(
            s, ins, FIRST, D("21"), source=PriceSourceKind.PROVIDER, provider="eodhd", priority=2
        )
        assert r.outcome == "kept"
        r = write_price(s, ins, FIRST, D("19"), source=PriceSourceKind.CSV)
        assert r.outcome == "replaced"
        r = write_price(
            s, ins, FIRST, D("22"), source=PriceSourceKind.PROVIDER, provider="yahoo", priority=1
        )
        assert r.outcome == "kept"  # a provider never overwrites a CSV price
        write_price(s, ins, FIRST, D("18"), source=PriceSourceKind.MANUAL)
        r = write_price(s, ins, FIRST, D("19"), source=PriceSourceKind.CSV)
        assert r.outcome == "kept"  # nor does a CSV overwrite a manual one


# ---------------------------------------------------------------------- budget (1d)


def test_one_request_per_instrument_provider_and_day(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    first = run(svc.refresh(TODAY))
    with factory() as s:
        rows = s.scalar(select(func.count()).select_from(m.Price))
    second = run(svc.refresh(TODAY))
    with factory() as s:
        assert s.scalar(select(func.count()).select_from(m.Price)) == rows  # criterion 2
    assert mk.count("eodhd.com") == 1
    assert first.fetched["eodhd"] == len(DAYS)
    assert second.fetched == {}


def test_daily_budget_is_never_exceeded(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    with factory.begin() as s:
        s.add(m.ProviderUsage(provider="eodhd", on_date=TODAY, requests=300))
    report = run(svc.refresh(TODAY))
    assert report.budget_exhausted == frozenset({"eodhd"})
    assert mk.count("eodhd.com") == 0


def test_no_request_without_open_position_or_watch(factory: sessionmaker[Session]) -> None:
    ids = seed(factory, held=False, watch=False)
    enable(factory, "eodhd", "yahoo")
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1, ADMIN)
    run(svc.refresh(TODAY))
    assert mk.count("eodhd.com") == 0
    assert mk.count("query1.finance.yahoo.com") == 0


def test_watch_downloads_without_position(factory: sessionmaker[Session]) -> None:
    ids = seed(factory, held=False, watch=True)
    enable(factory, "yahoo")
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1, ADMIN)
    run(svc.refresh(TODAY))
    assert len(prices(factory, ids["etf"])) == len(DAYS)


# ---------------------------------------------------------------------- auth (1g)


@pytest.mark.parametrize("status", [401, 403])
def test_auth_error_disables_provider_and_audits(
    factory: sessionmaker[Session], status: int
) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()
    mk.override = lambda _r: httpx.Response(status)
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    report = run(svc.refresh(TODAY))
    assert report.disabled_by_auth == frozenset({"eodhd"})
    assert mk.count("eodhd.com") == 1  # not retried
    with factory() as s:
        assert "eodhd" not in cfg.enabled_providers(s)
        actions = list(s.scalars(select(m.AuditLog.action)))
    assert "provider.disabled_auth" in actions


# ---------------------------------------------------------------------- review (4)


def test_jump_over_25_percent_needs_review_and_is_not_used(
    factory: sessionmaker[Session],
) -> None:
    from app.db.repository import SqlLedgerRepository

    ids = seed(factory)
    enable(factory, "eodhd")
    jumped = dict(SERIES)
    jump_day = DAYS[-3]
    for d in DAYS[-3:]:
        jumped[d] = SERIES[d] * D("1.5")
    svc = service(factory, market(jumped))
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    report = run(svc.refresh(TODAY))
    got = prices(factory, ids["fund"])
    assert report.flagged_for_review == 3
    assert [d for d, p in got.items() if p.needs_review] == DAYS[-3:]
    ledger = SqlLedgerRepository(factory).load(TODAY)
    found = ledger.prices.last_on_or_before(ids["fund"], TODAY)
    assert found is not None
    assert found[0] < jump_day
    svc.accept_review(ids["fund"], jump_day, ADMIN)
    assert not prices(factory, ids["fund"])[jump_day].needs_review


# ---------------------------------------------------------------------- egress (3)


def test_every_request_goes_to_allowed_hosts_with_allowed_data(
    factory: sessionmaker[Session],
) -> None:
    from app.prices.registry import allowed_hosts

    ids = seed(factory, watch=True)
    with factory.begin() as s:
        usd = m.Instrument(
            ticker="QZACME",
            name="Invented stock",
            kind="stock",
            asset_class="equity",
            currency="USD",
        )
        s.add(usd)
    enable(factory, "eodhd", "yahoo")
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1, ADMIN)
    confirm(svc, ids["etf"], "eodhd", "QZFIC0000113.XETRA", 2, ADMIN)
    run(svc.resolve_source(ids["etf"], "yahoo", ADMIN))
    run(svc.refresh(TODAY))
    hosts = {h for hs in allowed_hosts().values() for h in hs}
    allowed_params = {
        "q", "quotesCount", "newsCount", "listsCount", "range", "interval", "period1", "period2",
        "includeAdjustedClose", "from", "to", "period", "fmt", "limit", "startPeriod",
        "endPeriod", "format", "detail", "api_token",
    }  # fmt: skip
    assert mk.requests
    for r in mk.requests:
        assert r.url.scheme == "https"
        assert r.url.host in hosts
        assert set(r.url.params) <= allowed_params
        assert "cookie" not in r.headers
        for value in r.url.params.values():  # identifiers, dates, numbers, constants, the key
            assert re.fullmatch(r"[A-Za-z0-9._-]{1,40}", value), value
        for segment in r.url.path.split("/")[1:]:  # path: fixed parts and one symbol or ISIN
            assert re.fullmatch(r"[A-Za-z0-9._+-]{1,40}", segment), segment
        if "api_token" in r.url.params:
            assert r.url.host == "eodhd.com"
        assert "Invented" not in str(r.url)
        assert "200" not in r.url.params.get("q", "")


# ---------------------------------------------------------------------- offline (5)


def test_offline_refresh_does_not_fail_and_valuation_is_stale(
    factory: sessionmaker[Session],
) -> None:
    from app.core.calc import Calculator
    from app.core.calc.flags import Flag
    from app.db.repository import SqlLedgerRepository

    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()

    def offline(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("offline", request=req)

    mk.override = offline
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    svc.set_manual(ids["fund"], FIRST, D("20"), ADMIN)
    report = run(svc.refresh(TODAY))
    assert report.failures == {"eodhd": "E_PROVIDER_NETWORK"}
    from app.core.types import Scope, ScopeKind

    calc = Calculator(SqlLedgerRepository(factory).load(TODAY))
    holdings = calc.holdings(Scope(ScopeKind.ACCOUNT, ids["account"]), TODAY)
    fund = [h for h in holdings if h.instrument_id == ids["fund"]]
    assert fund
    assert fund[0].flags & Flag.STALE_PRICE


def test_a_failed_download_is_logged_by_provider_and_closed_code(
    factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    """ASVS 9.2.5: a TLS or network failure towards a provider leaves a log line (code only)."""
    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()

    def broken(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED]", request=req)

    mk.override = broken
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    with caplog.at_level(logging.WARNING, logger="caudal.prices"):
        run(svc.refresh(TODAY))
    lines = [r for r in caplog.records if r.getMessage() == "W_PROVIDER_FAILED"]
    assert lines
    assert lines[0].__dict__["caudal_fields"]["error"] == "E_PROVIDER_NETWORK"
    # Only Caudal's own lines: another test may have left SQL echo on, which is outside this check.
    own = "\n".join(r.getMessage() + repr(r.__dict__.get("caudal_fields")) for r in caplog.records
                     if r.name.startswith("caudal"))  # fmt: skip
    assert "CERTIFICATE" not in own
    assert "QZFIC" not in own


def test_global_switch_off_sends_nothing(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    with factory.begin() as s:
        cfg.set_prices_auto(s, False, ADMIN)
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    assert run(svc.refresh(TODAY)).skipped == "W_PRICES_OFF"
    assert mk.requests == []


def test_admin_only_operations(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    svc = service(factory, market())
    with pytest.raises(PermissionError):
        confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, VIEWER)
    with pytest.raises(PermissionError):
        svc.set_manual(ids["fund"], FIRST, D("1"), VIEWER)


# ---------------------------------------------------------------------- confirmation (PRE-T4)


def test_only_a_recently_resolved_candidate_can_be_confirmed(
    factory: sessionmaker[Session],
) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    svc = service(factory, market())
    with pytest.raises(ServiceError) as e:
        svc.confirm_source(ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    assert e.value.code == "E_SOURCE_NOT_RESOLVED"
    run(svc.resolve_source(ids["fund"], "eodhd", ADMIN))
    with pytest.raises(ServiceError) as e:
        svc.confirm_source(ids["fund"], "eodhd", "SOMETHING.ELSE", 1, ADMIN)
    assert e.value.code == "E_SOURCE_NOT_RESOLVED"
    with pytest.raises(ServiceError):  # candidates belong to one instrument
        svc.confirm_source(ids["etf"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    svc.confirm_source(ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    with factory() as s:
        assert s.get(m.InstrumentPriceSource, (ids["fund"], "eodhd")).confirmed_at  # type: ignore[union-attr]


def test_old_candidates_expire(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    svc = service(factory, market())
    svc._candidates[(ids["fund"], "eodhd")] = (
        time.monotonic() - 3601,
        {"QZFIC0000014.EUFUND": "EUR"},
    )
    with pytest.raises(ServiceError) as e:
        svc.confirm_source(ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    assert e.value.code == "E_SOURCE_NOT_RESOLVED"


@pytest.mark.parametrize(
    ("provider", "symbol", "currency", "ok"),
    [
        ("eodhd", "QZFIC0000014.EUFUND", "USD", False),
        ("eodhd", "QZFIC0000014.EUFUND", None, False),  # EODHD quotes carry no currency
        ("yahoo", "QZETF1.DE", "USD", False),
        ("yahoo", "QZETF1.DE", None, True),  # Yahoo checks the currency of every quote
    ],
)
def test_candidate_currency_must_be_the_instrument_currency(
    factory: sessionmaker[Session], provider: str, symbol: str, currency: str | None, ok: bool
) -> None:
    ids = seed(factory)
    svc = service(factory, market())
    ins = ids["fund"] if provider == "eodhd" else ids["etf"]
    svc._candidates[(ins, provider)] = (time.monotonic(), {symbol: currency})
    if ok:
        svc.confirm_source(ins, provider, symbol, 1, ADMIN)
    else:
        with pytest.raises(ServiceError) as e:
            svc.confirm_source(ins, provider, symbol, 1, ADMIN)
        assert e.value.code == "E_SOURCE_CURRENCY"


def test_new_source_is_checked_against_the_nearest_later_price(
    factory: sessionmaker[Session],
) -> None:
    # The only known price is a manual one after the start of the new source's history, so
    # "the previous price" would not check the first quotes: the nearest one does.
    ids = seed(factory)
    enable(factory, "eodhd")
    svc = service(factory, market({d: v * 3 for d, v in SERIES.items()}))
    svc.set_manual(ids["fund"], date(2025, 12, 1), D("20"), ADMIN)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    run(svc.refresh(TODAY))
    got = prices(factory, ids["fund"])
    assert got[FIRST].needs_review
    assert all(p.needs_review for p in got.values() if p.provider == "eodhd")


def test_new_source_close_to_known_prices_is_accepted(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    svc = service(factory, market())
    svc.set_manual(ids["fund"], date(2025, 12, 1), SERIES[date(2025, 12, 1)], ADMIN)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    report = run(svc.refresh(TODAY))
    assert report.flagged_for_review == 0


def test_an_unexpected_error_in_one_provider_does_not_stop_the_run(
    factory: sessionmaker[Session],
) -> None:
    ids = seed(factory, watch=True)
    enable(factory, "eodhd", "yahoo")
    mk = market()
    mk.override = lambda r: (
        httpx.Response(429, headers={"Retry-After": "nonsense"}, json={})
        if r.url.host != "eodhd.com"
        else None
    )
    svc = service(factory, mk)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    report = run(svc.refresh(TODAY))
    assert "yahoo" in report.failures
    assert prices(factory, ids["fund"])  # the other instrument still got its prices


@pytest.mark.parametrize("status", [402, 429])
def test_quota_answer_stops_requests_to_that_provider_for_the_day(
    factory: sessionmaker[Session], status: int
) -> None:
    ids = seed(factory, watch=True)
    enable(factory, "eodhd")
    mk = market()
    mk.override = lambda r: httpx.Response(status) if r.url.host == "eodhd.com" else None
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    confirm(svc, ids["etf"], "eodhd", "QZFIC0000113.XETRA", 1)
    report = run(svc.refresh(TODAY))
    assert report.failures["eodhd"] == "E_PROVIDER_QUOTA"
    assert "eodhd" in report.budget_exhausted
    sent = mk.count("eodhd.com")
    assert sent == (1 if status == 402 else 4)  # 429 is retried; the second instrument is not
    with factory() as s:
        assert s.get(m.ProviderUsage, ("eodhd", TODAY)).requests >= 300  # type: ignore[union-attr]


def test_movement_currencies_get_their_rate_and_earlier_dates_are_backfilled(
    factory: sessionmaker[Session],
) -> None:
    ids = seed(factory, held=False)
    with factory.begin() as s:  # dollars in a euro account, and a late rate already stored
        s.add(
            m.Movement(
                account_id=ids["account"],
                type=MovementType.CONTRIBUTION,
                trade_date=FIRST,
                amount=D("5"),
                currency="USD",
                origin=m.MovementOrigin.MANUAL,
            )
        )
        s.add(m.FxRate(currency="USD", on_date=DAYS[-1], per_eur=D("1.1"), source=m.FxSource.ECB))
    mk = market()
    mk.fx["USD"].update({d: D("1.2") for d in weekdays(date(2025, 10, 20), FIRST)})
    run(service(factory, mk).refresh(TODAY))
    with factory() as s:
        earliest = s.scalar(select(func.min(m.FxRate.on_date)).where(m.FxRate.currency == "USD"))
    assert earliest is not None
    assert date(2025, 10, 20) <= earliest < FIRST


def test_asset_and_loan_currencies_get_their_rate_within_floor_and_budget(
    factory: sessionmaker[Session],
) -> None:
    """SPEC 13 row 8c, criterion 21: what an asset or a loan is held in is downloaded, never
    from before the first ECB day, and within the daily budget."""
    seed(factory, held=False)
    with factory.begin() as s:
        s.add(
            m.Asset(
                name="Invented cabin",
                asset_class=m.AssetClass.REAL_ESTATE,
                subtype=m.AssetSubtype.HOME,
                currency="NOK",
                acquired_on=date(1990, 6, 1),
                acquisition_price=D("1"),
                model=m.ValuationModelKind.NONE,
            )
        )
        s.add(
            m.Loan(
                name="Invented loan",
                purpose=m.LoanPurpose.PERSONAL,
                currency="CHF",
                principal=D("1000"),
                signed_on=date(2025, 1, 2),
                first_payment_on=date(2025, 2, 2),
                n_payments=12,
                frequency=m.LoanFrequency.MONTHLY,
                system=m.LoanSystem.FRENCH,
                rate_type=m.LoanRateType.FIXED,
                initial_rate_pct=D("3"),
            )
        )
    mk = market()
    svc = service(factory, mk)
    run(svc.refresh(TODAY))
    sent = [r for r in mk.requests if "ecb" in r.url.host]
    assert len(sent) == 1
    url = str(sent[0].url)
    assert "NOK" in url
    assert "CHF" in url
    start = date.fromisoformat(dict(sent[0].url.params)["startPeriod"])
    assert date(1998, 12, 20) <= start <= date(1999, 1, 4)

    with factory.begin() as s:  # spend the budget of the day: nothing else leaves
        usage = s.get(m.ProviderUsage, ("ecb", TODAY))
        assert usage is not None
        usage.requests = 10_000
    before = len(mk.requests)
    report = run(svc.refresh(TODAY))
    assert "ecb" in report.budget_exhausted
    assert len([r for r in mk.requests[before:] if "ecb" in r.url.host]) == 0
