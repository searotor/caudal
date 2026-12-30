"""More price service rules: back-off, manual refresh, budgets, fallback gaps, reloads, audit
author, priorities and the daily job's limits (SPEC 7.2, 7.5; review findings of phase 2)."""

from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import Actor, Role
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.prices import settings as cfg
from app.prices.keys import FileProviderKeyStore, KeyStoreError
from app.prices.price_csv import PriceCsvImporter
from app.prices.scheduler import DailyJob
from app.prices.service import ServiceError, SqlPriceService, business_days
from app.prices.types import ApiKey, RefreshReport
from tests.prices.fakes import FakeMarket, Series
from tests.prices.test_service import (
    ADMIN,
    DAYS,
    FIRST,
    ISIN_ETF,
    ISIN_FUND,
    SERIES,
    TODAY,
    confirm,
    enable,
    market,
    prices,
    run,
    seed,
    service,
)

D = Decimal
HEAD = "instrument;date;price;currency\n"
USER = Actor(kind="user", id="42", role=Role.ADMIN)


def src(factory: sessionmaker[Session], ins: int, provider: str) -> m.InstrumentPriceSource:
    with factory() as s:
        row = s.get(m.InstrumentPriceSource, (ins, provider))
        assert row is not None
        s.expunge(row)
        return row


def usage(factory: sessionmaker[Session], provider: str, on: date = TODAY) -> int:
    with factory() as s:
        row = s.get(m.ProviderUsage, (provider, on))
        return 0 if row is None else row.requests


# ---------------------------------------------------------------------- back-off and keys


def test_backoff_after_five_consecutive_failures(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    with factory.begin() as s:
        row = s.get(m.InstrumentPriceSource, (ids["fund"], "eodhd"))
        assert row is not None
        row.consecutive_failures = 6  # waits 2 days after the last attempt
        row.last_attempt_on = TODAY - timedelta(days=1)
    run(svc.refresh(TODAY))
    assert mk.count("eodhd.com") == 0
    with factory.begin() as s:
        s.get(m.InstrumentPriceSource, (ids["fund"], "eodhd")).last_attempt_on = TODAY - timedelta(  # type: ignore[union-attr]
            days=2
        )
    run(svc.refresh(TODAY))
    assert mk.count("eodhd.com") == 1
    assert src(factory, ids["fund"], "eodhd").consecutive_failures == 0


def test_missing_key_is_reported_and_sends_nothing(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()
    svc = SqlPriceService(factory, mk.client(), None, today=lambda: TODAY)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    report = run(svc.refresh(TODAY))
    assert report.failures == {"eodhd": "E_PROVIDER_NO_KEY"}
    assert mk.count("eodhd.com") == 0


def test_damaged_key_file_does_not_stop_the_run(
    factory: sessionmaker[Session], tmp_path: Path
) -> None:
    ids = seed(factory, watch=True)
    enable(factory, "eodhd", "yahoo")
    (tmp_path / "provider_keys.json").write_text("{not json")
    (tmp_path / "provider_keys.json").chmod(0o600)
    keys = FileProviderKeyStore(tmp_path, factory, secrets_dir=None)
    mk = market()
    svc = SqlPriceService(factory, mk.client(), keys, today=lambda: TODAY)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1)
    report = run(svc.refresh(TODAY))
    assert report.failures["eodhd"] == "E_KEYS_INVALID"
    assert prices(factory, ids["etf"])  # the other provider still worked


def test_key_file_readable_by_others_is_made_private_again(
    factory: sessionmaker[Session], tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    keys = FileProviderKeyStore(tmp_path, factory, secrets_dir=None)
    keys.set("eodhd", ApiKey("test-key-0123456789"), ADMIN)
    file = tmp_path / "provider_keys.json"
    file.chmod(0o644)
    assert keys.get("eodhd") == ApiKey("test-key-0123456789")
    assert file.stat().st_mode & 0o777 == 0o600
    assert "W_KEYS_MODE_FIXED" in caplog.text
    assert "test-key" not in caplog.text


def test_key_file_with_another_name_is_refused_and_can_be_replaced(
    factory: sessionmaker[Session], tmp_path: Path
) -> None:
    keys = FileProviderKeyStore(tmp_path, factory, secrets_dir=None)
    keys.set("eodhd", ApiKey("test-key-0123456789"), ADMIN)
    file, other = tmp_path / "provider_keys.json", tmp_path / "other"
    file.chmod(0o644)
    other.hardlink_to(file)
    with pytest.raises(KeyStoreError) as e:
        keys.get("eodhd")
    assert e.value.code == "E_KEYS_MODE"
    keys.set("eodhd", ApiKey("new-key-0123456789"), ADMIN)
    assert keys.get("eodhd") == ApiKey("new-key-0123456789")
    assert "test-key-0123456789" in other.read_text()  # the other name was not written to


@pytest.mark.parametrize("damage", ["text", "link", "folder_link", "big"])
def test_a_key_can_be_saved_or_deleted_over_a_damaged_file(
    factory: sessionmaker[Session], tmp_path: Path, damage: str
) -> None:
    keys = FileProviderKeyStore(tmp_path, factory, secrets_dir=None)
    file, target = tmp_path / "provider_keys.json", tmp_path / "target"
    target.write_text("untouched")
    for key in (ApiKey("new-key-0123456789"), None):
        file.unlink(missing_ok=True)
        if damage == "text":
            file.write_text("{not json")
        elif damage == "big":
            file.write_text(" " * 100_000)
        else:
            file.symlink_to(target if damage == "link" else tmp_path)
        with pytest.raises(KeyStoreError):
            keys.get("eodhd")
        keys.set("eodhd", key, ADMIN)
        assert keys.get("eodhd") == key
        assert target.read_text() == "untouched"
        assert file.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("date_", ["", "yesterday", "2025-13-01T00:00:00+00:00"])
def test_a_key_without_a_valid_date_is_a_damaged_file(
    factory: sessionmaker[Session], tmp_path: Path, date_: str
) -> None:
    keys = FileProviderKeyStore(tmp_path, factory, secrets_dir=None)
    entry = {"key": "k" * 20, "set_at": date_}
    keys.path.write_text(json.dumps({"keys": {"eodhd": entry}}))
    with pytest.raises(KeyStoreError) as e:
        keys.is_set("eodhd")
    assert e.value.code == "E_KEYS_INVALID"


@pytest.mark.parametrize("kind", ["folder", "pipe"])
def test_something_else_in_the_place_of_the_key_file(
    factory: sessionmaker[Session], tmp_path: Path, kind: str
) -> None:
    keys = FileProviderKeyStore(tmp_path, factory, secrets_dir=None)
    keys.path.mkdir() if kind == "folder" else os.mkfifo(keys.path)
    before = len(list(Path("/proc/self/fd").iterdir()))
    for _ in range(5):
        with pytest.raises(KeyStoreError) as e:
            keys.is_set("eodhd")
        assert e.value.code == "E_KEYS_INVALID"
    assert len(list(Path("/proc/self/fd").iterdir())) == before  # no descriptor is left open
    if kind == "folder":
        with pytest.raises(KeyStoreError) as e:
            keys.set("eodhd", ApiKey("new-key-0123456789"), ADMIN)
        assert e.value.code == "E_KEYS_SAVE"
        assert [p.name for p in tmp_path.iterdir() if p.name.startswith(".provider")] == []


def test_a_leftover_temporary_file_does_not_block_saving(
    factory: sessionmaker[Session], tmp_path: Path
) -> None:
    (tmp_path / f".provider_keys.json.{os.getpid()}.tmp").write_text("old")
    keys = FileProviderKeyStore(tmp_path, factory, secrets_dir=None)
    keys.set("eodhd", ApiKey("test-key-0123456789"), ADMIN)
    assert keys.get("eodhd") is not None
    assert not [
        p
        for p in tmp_path.iterdir()
        if p.name.endswith(".tmp") and p.name != (f".provider_keys.json.{os.getpid()}.tmp")
    ]


# ---------------------------------------------------------------------- budgets


def test_administrator_can_lower_the_daily_budget(factory: sessionmaker[Session]) -> None:
    ids = seed(factory, watch=True)
    enable(factory, "eodhd")
    with factory.begin() as s:
        cfg.set_daily_budget(s, "eodhd", 1, ADMIN)
        with pytest.raises(cfg.SettingError):
            cfg.set_daily_budget(s, "eodhd", 301, ADMIN)  # never above the code ceiling
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    confirm(svc, ids["etf"], "eodhd", "QZFIC0000113.XETRA", 1)
    report = run(svc.refresh(TODAY))
    assert mk.count("eodhd.com") == 1
    assert "eodhd" in report.budget_exhausted


def test_yahoo_resolve_reserves_all_its_requests(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "yahoo")
    mk = market()
    svc = service(factory, mk)
    with factory.begin() as s:
        s.add(m.ProviderUsage(provider="yahoo", on_date=TODAY, requests=297))
    with pytest.raises(ServiceError) as e:
        run(svc.resolve_source(ids["etf"], "yahoo", ADMIN))
    assert e.value.code == "E_PROVIDER_BUDGET"
    assert mk.requests == []


def test_retries_are_charged_to_the_budget(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()
    calls = 0

    def flaky(_r: httpx.Request) -> httpx.Response | None:
        nonlocal calls
        calls += 1
        return httpx.Response(503) if calls <= 2 else None

    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    mk.override = flaky
    run(svc.refresh(TODAY))
    assert usage(factory, "eodhd") == mk.count("eodhd.com") == 3


# ---------------------------------------------------------------------- manual refresh


def test_refresh_now_is_limited_to_once_every_five_minutes(
    factory: sessionmaker[Session],
) -> None:
    seed(factory)
    svc = service(factory, market())
    run(svc.refresh_now(TODAY))
    with pytest.raises(ServiceError) as e:
        run(svc.refresh_now(TODAY))
    assert e.value.code == "E_REFRESH_TOO_SOON"


def test_refresh_now_of_one_instrument_asks_only_for_it(
    factory: sessionmaker[Session],
) -> None:
    ids = seed(factory, watch=True)
    enable(factory, "yahoo")
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1)
    cands = run(svc.resolve_source(ids["fund"], "yahoo", ADMIN))
    svc.confirm_source(ids["fund"], "yahoo", cands[0].provider_symbol, None, ADMIN)
    ecb = mk.count("ecb.europa.eu")
    report = run(svc.refresh_now(TODAY, ids["etf"]))
    assert report.instruments == 1
    assert prices(factory, ids["etf"])
    assert not prices(factory, ids["fund"])
    # Its own 5-minute limit: the same instrument waits, another one and "all" do not.
    with pytest.raises(ServiceError) as e:
        run(svc.refresh_now(TODAY, ids["etf"]))
    assert e.value.code == "E_REFRESH_TOO_SOON"
    run(svc.refresh_now(TODAY, ids["fund"]))
    assert prices(factory, ids["fund"])
    assert mk.count("ecb.europa.eu") == ecb  # one instrument's button asks for no rates
    calls = mk.count("query1.finance.yahoo.com")
    everything = run(svc.refresh_now(TODAY))
    assert (everything.instruments, everything.asked) == (2, 2)
    # Both were already asked today: a button asks again, the price may have come out since.
    assert mk.count("query1.finance.yahoo.com") == calls + 2
    with pytest.raises(ServiceError) as e:
        run(svc.refresh_now(TODAY))
    assert e.value.code == "E_REFRESH_TOO_SOON"
    with pytest.raises(ServiceError) as e:
        run(svc.refresh_now(TODAY, 999_999))
    assert e.value.code == "E_NOT_FOUND"


def test_manual_only_provider_is_asked_only_by_the_button(
    factory: sessionmaker[Session],
) -> None:
    ids = seed(factory, watch=True)
    enable(factory, "yahoo")
    with factory.begin() as s:
        cfg.set_provider_manual_only(s, "yahoo", True, ADMIN)
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1)
    run(svc.refresh(TODAY))  # the daily job
    assert mk.count("query1.finance.yahoo.com") == 0
    run(svc.refresh_now(TODAY))
    assert mk.count("query1.finance.yahoo.com") == 1
    assert prices(factory, ids["etf"])


def test_yahoo_can_price_a_fund(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "yahoo")
    mk = market()
    svc = service(factory, mk)
    cands = run(svc.resolve_source(ids["fund"], "yahoo", ADMIN))
    assert [c.provider_symbol for c in cands] == ["QZFUND.F"]
    svc.confirm_source(ids["fund"], "yahoo", "QZFUND.F", None, ADMIN)
    run(svc.refresh(TODAY))
    got = prices(factory, ids["fund"])
    assert {d: p.price for d, p in got.items()} == {d: SERIES[d] for d in DAYS}


# ---------------------------------------------------------------------- fallback gaps


def _etf_with_fallback(
    factory: sessionmaker[Session], mk: FakeMarket
) -> tuple[SqlPriceService, int]:
    ids = seed(factory, watch=True)
    enable(factory, "eodhd", "yahoo")
    svc = service(factory, mk)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1)
    confirm(svc, ids["etf"], "eodhd", "QZFIC0000113.XETRA", 2)
    return svc, ids["etf"]


def test_fallback_is_not_asked_for_days_after_the_primary_last_quote(
    factory: sessionmaker[Session],
) -> None:
    late = {d: v for d, v in SERIES.items() if d < TODAY}  # the primary has no value for today
    mk = market()
    mk.yahoo["QZETF1.DE"] = Series("EUR", late, isin=ISIN_ETF)
    svc, etf = _etf_with_fallback(factory, mk)
    run(svc.refresh(TODAY))  # the year before the primary's history is a real gap...
    asked = [r for r in mk.requests if r.url.host == "eodhd.com"]
    assert len(asked) == 1
    assert date.fromisoformat(asked[0].url.params["to"]) < TODAY  # ...today is not yet
    assert TODAY not in prices(factory, etf)


def test_fallback_fills_a_gap_once_and_does_not_ask_again_for_it(
    factory: sessionmaker[Session],
) -> None:
    hole = date(2025, 12, 17)
    mk = market()
    mk.yahoo["QZETF1.DE"] = Series(
        "EUR", {d: v for d, v in SERIES.items() if d != hole}, isin=ISIN_ETF
    )
    mk.eodhd["QZFIC0000113.XETRA"] = Series(
        "EUR", {d: v for d, v in SERIES.items() if d != hole}, isin=ISIN_ETF
    )  # neither has it: a holiday of that market
    svc, etf = _etf_with_fallback(factory, mk)
    run(svc.refresh(TODAY))
    assert mk.count("eodhd.com") == 1
    for on in (date(2026, 1, 1), date(2026, 1, 2)):  # the primary goes on, up to date
        mk.yahoo["QZETF1.DE"].prices[on] = D("101")
    for day in (date(2026, 1, 2), date(2026, 1, 5)):
        mk.requests.clear()
        svc._today = lambda day=day: day
        run(svc.refresh(day))
        assert mk.count("eodhd.com") == 0
    assert hole not in prices(factory, etf)


def test_a_late_primary_does_not_leave_the_instrument_without_prices(
    factory: sessionmaker[Session],
) -> None:
    """1.1.2. The primary answers, but its last value is of four business days ago: the second one
    is asked for the days after it, and gives way as soon as the primary has them."""
    late = {d: v for d, v in SERIES.items() if d < date(2025, 12, 24)}
    mk = market()
    mk.yahoo["QZETF1.DE"] = Series("EUR", dict(late), isin=ISIN_ETF)
    mk.eodhd["QZFIC0000113.XETRA"] = Series("EUR", {d: v + 1 for d, v in SERIES.items()},
                                            isin=ISIN_ETF)  # fmt: skip
    svc, etf = _etf_with_fallback(factory, mk)
    run(svc.refresh(TODAY))
    got = prices(factory, etf)
    missing = [d for d in SERIES if date(2025, 12, 24) <= d < TODAY]
    assert missing
    assert all(got[d].price == SERIES[d] + 1 for d in missing)
    assert all(got[d].price == SERIES[d] for d in late if d in got)
    mk.yahoo["QZETF1.DE"].prices.update({d: SERIES[d] for d in missing})
    svc._today = lambda: TODAY + timedelta(days=1)
    run(svc.refresh(TODAY + timedelta(days=1)))
    got = prices(factory, etf)
    assert all(got[d].price == SERIES[d] for d in missing)


# ---------------------------------------------------------------------- the button (1.1.2)


def test_a_button_in_the_morning_does_not_cancel_the_job_of_the_evening(
    factory: sessionmaker[Session],
) -> None:
    ids = seed(factory, watch=True)
    enable(factory, "yahoo")
    mk = market()
    mk.yahoo["QZETF1.DE"] = Series(
        "EUR", {d: v for d, v in SERIES.items() if d < TODAY}, isin=ISIN_ETF
    )
    svc = service(factory, mk)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1)
    assert run(svc.refresh_now(TODAY)).asked == 1
    assert TODAY not in prices(factory, ids["etf"])
    mk.yahoo["QZETF1.DE"].prices[TODAY] = SERIES[TODAY]  # it comes out in the afternoon
    assert run(svc.refresh(TODAY)).asked == 1
    assert prices(factory, ids["etf"])[TODAY].price == SERIES[TODAY]
    assert run(svc.refresh(TODAY)).asked == 0  # the job itself, once a day


def test_a_repeated_button_leaves_the_requests_of_the_job(factory: sessionmaker[Session]) -> None:
    """A daily limit of three: the first press spends one, the second one, and the last one is
    for the job."""
    ids = seed(factory, watch=True)
    enable(factory, "yahoo")
    with factory.begin() as s:
        cfg.set_daily_budget(s, "yahoo", 3, ADMIN)
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1)
    assert usage(factory, "yahoo") == 0
    for asked, reason in ((1, {}), (1, {}), (0, {"yahoo": "kept"})):
        svc._last_manual_refresh.clear()  # not the five minutes, which are another rule
        report = run(svc.refresh_now(TODAY))
        assert (report.asked, dict(report.not_asked)) == (asked, reason)
        assert report.budget_exhausted == frozenset()
    assert run(svc.refresh(TODAY)).asked == 1
    svc._last_manual_refresh.clear()
    assert run(svc.refresh_now(TODAY)).budget_exhausted == {"yahoo"}


def test_a_button_says_why_nothing_was_asked(factory: sessionmaker[Session]) -> None:
    ids = seed(factory, watch=True)
    enable(factory, "yahoo")
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1)
    with factory.begin() as s:
        cfg.disable_provider(s, "yahoo", ADMIN)
    report = run(svc.refresh_now(TODAY))
    assert (report.asked, dict(report.not_asked)) == (0, {"yahoo": "disabled"})
    assert dict(run(svc.refresh(TODAY)).not_asked) == {}  # the job says nothing
    enable(factory, "yahoo")
    with factory.begin() as s:
        row = s.get(m.InstrumentPriceSource, (ids["etf"], "yahoo"))
        assert row is not None
        row.consecutive_failures, row.last_attempt_on = 6, TODAY - timedelta(days=1)
    svc._last_manual_refresh.clear()
    assert dict(run(svc.refresh_now(TODAY)).not_asked) == {"yahoo": "waiting"}


def test_a_fallback_that_is_late_too_is_asked_again(factory: sessionmaker[Session]) -> None:
    """The primary is stuck and the fallback publishes three business days later: each day comes
    in the end, and none is taken for a holiday before it is published."""
    mk = market()
    mk.today = date(2026, 1, 20)
    stuck = {d: v for d, v in SERIES.items() if d < date(2025, 12, 24)}
    mk.yahoo["QZETF1.DE"] = Series("EUR", stuck, isin=ISIN_ETF)
    mk.eodhd["QZFIC0000113.XETRA"] = Series("EUR", {}, isin=ISIN_ETF)
    late = mk.eodhd["QZFIC0000113.XETRA"].prices
    late.update({d: D("90") for d in SERIES if d < date(2025, 12, 24)})
    svc, etf = _etf_with_fallback(factory, mk)
    days = business_days(date(2025, 12, 24), date(2026, 1, 20))
    for n, day in enumerate(days):
        if day < TODAY:
            continue
        late.update({d: D("90") for d in days[: n - 2]})
        svc._today = lambda day=day: day
        run(svc.refresh(day))
    got = prices(factory, etf)
    assert all(d in got for d in days[:-3])


def test_insisting_with_the_button_does_not_stop_the_job(factory: sessionmaker[Session]) -> None:
    """Five presses while the provider fails are one failure of the day, not five."""
    ids = seed(factory, watch=True)
    enable(factory, "yahoo")
    mk = market()
    mk.override = lambda request: httpx.Response(500)
    svc = service(factory, mk)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1)
    for _ in range(6):
        svc._last_manual_refresh.clear()
        run(svc.refresh_now(TODAY))
    with factory() as s:
        row = s.get(m.InstrumentPriceSource, (ids["etf"], "yahoo"))
        assert row is not None
        assert row.consecutive_failures == 1
    mk.override = None
    assert run(svc.refresh(TODAY)).asked == 1
    assert prices(factory, ids["etf"])


def test_nothing_is_kept_once_the_job_has_run(factory: sessionmaker[Session]) -> None:
    """Also when it ran before a restart: then the time of the job says it."""
    ids = seed(factory, watch=True)
    enable(factory, "yahoo")
    with factory.begin() as s:
        cfg.set_daily_budget(s, "yahoo", 3, ADMIN)
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["etf"], "yahoo", "QZETF1.DE", 1)
    assert run(svc.refresh(TODAY)).asked == 1
    assert run(svc.refresh_now(TODAY)).asked == 1
    again = service(factory, mk)
    again._now = lambda: datetime(2026, 1, 2, 23, 5, tzinfo=UTC)  # the job is at 22:30
    assert run(again.refresh_now(TODAY)).asked == 1
    again._last_manual_refresh.clear()
    assert run(again.refresh_now(TODAY)).budget_exhausted == {"yahoo"}
    assert not again._job_to_come(TODAY)
    again._now = lambda: datetime(2026, 1, 2, 22, 45, tzinfo=UTC)
    assert again._job_to_come(TODAY)


def test_the_rates_of_the_job_are_kept_too(factory: sessionmaker[Session]) -> None:
    seed(factory)
    with factory.begin() as s:
        s.add(m.Asset(name="Invented boat", asset_class=m.AssetClass.REAL_ESTATE,
                      subtype=m.AssetSubtype.HOME, currency="NOK",
                      acquired_on=date(2025, 6, 1), acquisition_price=D(1),
                      model=m.ValuationModelKind.NONE))  # fmt: skip
    mk = market()
    svc = service(factory, mk)
    for _ in range(12):
        svc._last_manual_refresh.clear()
        report = run(svc.refresh_now(TODAY))
    assert dict(report.not_asked) == {"ecb": "kept"}
    before = mk.count("data-api.ecb.europa.eu")
    assert before == 9
    run(svc.refresh(TODAY))
    assert mk.count("data-api.ecb.europa.eu") == before + 1


# ---------------------------------------------------------------------- reloads


def test_symbol_change_downloads_the_whole_history_again(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()
    mk.eodhd["QZFIC0000014.OTHER"] = Series(
        "EUR", {d: v + 1 for d, v in SERIES.items()}, isin=ISIN_FUND
    )
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    run(svc.refresh(TODAY))
    svc._today = lambda: TODAY + timedelta(days=1)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.OTHER", 1)
    run(svc.refresh(TODAY + timedelta(days=1)))
    got = prices(factory, ids["fund"])
    assert got[FIRST].price == SERIES[FIRST] + 1
    assert src(factory, ids["fund"], "eodhd").reload_from is None


def test_csv_rollback_restores_the_provider_prices_it_replaced(
    factory: sessionmaker[Session],
) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    run(svc.refresh(TODAY))
    old = date(2025, 11, 10)
    imp = PriceCsvImporter(factory, today=lambda: TODAY)
    pv = imp.preview(
        (HEAD + f"{ISIN_FUND};{old};{SERIES[old] + D('0.5')};EUR\n").encode(),
        "p.csv",
        ADMIN,
    )
    imp.commit(pv.batch_id, ADMIN)
    imp.rollback(pv.batch_id, ADMIN)
    back = prices(factory, ids["fund"])[old]  # the replaced provider price is restored at once
    assert back.price == SERIES[old]
    assert back.source is m.PriceSourceKind.PROVIDER
    run(svc.refresh(TODAY))  # same day: the rollback allows a new request
    assert prices(factory, ids["fund"])[old].price == SERIES[old]


# ---------------------------------------------------------------------- audit and priorities


def test_audit_records_the_administrator_not_system(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    with factory.begin() as s:
        cfg.enable_provider(s, "eodhd", USER)
    svc = service(factory, market())
    svc._candidates[(ids["fund"], "eodhd")] = (
        time.monotonic(),
        {"QZFIC0000014.EUFUND": "EUR"},
    )
    svc.confirm_source(ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, USER)
    svc.set_manual(ids["etf"], FIRST, D("10"), USER)
    with factory() as s:
        rows = s.scalars(
            select(m.AuditLog).where(
                m.AuditLog.object_type.in_(["setting", "instrument_price_source"])
            )
        ).all()
    assert rows
    assert {(r.actor_kind.value, r.actor_id) for r in rows} == {("user", "42")}


def test_priorities_default_by_kind_and_never_collide(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    svc = service(factory, market())
    svc.set_source(ids["etf"], "eodhd", "QZFIC0000113.XETRA", None, ADMIN)
    assert src(factory, ids["etf"], "eodhd").priority == 2  # etf: yahoo first, eodhd second
    with pytest.raises(ServiceError) as e:
        svc.set_source(ids["etf"], "yahoo", "QZETF1.DE", 2, ADMIN)
    assert e.value.code == "E_PRIORITY_TAKEN"
    svc.set_source(ids["etf"], "yahoo", "QZETF1.DE", None, ADMIN)
    assert src(factory, ids["etf"], "yahoo").priority == 1


def test_accept_review_takes_a_whole_run_of_days(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    svc = service(factory, market({d: v * 2 for d, v in SERIES.items()}))
    svc.set_manual(ids["fund"], date(2025, 10, 31), D("20"), ADMIN)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    run(svc.refresh(TODAY))
    assert svc.accept_review(ids["fund"], FIRST, ADMIN, through=TODAY) == len(DAYS)
    assert not any(p.needs_review for p in prices(factory, ids["fund"]).values())


# ---------------------------------------------------------------------- cache and daily job


def test_refresh_invalidates_the_cache_from_the_first_changed_day(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    calls: list[tuple[frozenset[int], date]] = []

    def record(_self: SqlLedgerRepository, accounts: frozenset[int], on: date) -> None:
        calls.append((frozenset(accounts), on))

    monkeypatch.setattr(SqlLedgerRepository, "invalidate_cache", record)
    svc = service(factory, market())
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    run(svc.refresh(TODAY))
    assert (frozenset({ids["account"]}), FIRST) in calls


class _Slow:
    async def refresh(self, until: date) -> RefreshReport:
        await asyncio.sleep(5)
        raise AssertionError("not reached")


class _Broken:
    async def refresh(self, until: date) -> RefreshReport:
        raise RuntimeError("boom")


@pytest.mark.parametrize("svc", [_Slow(), _Broken()])
def test_daily_job_survives_timeouts_and_errors(
    factory: sessionmaker[Session], svc: object
) -> None:
    job = DailyJob(factory, svc, max_seconds=0.05)  # type: ignore[arg-type]
    assert asyncio.run(job.run()) is None


# ---------------------------------------------------------------------- exchange rates


def test_fx_downloads_incrementally_and_corrects_a_rate(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        s.add(m.Setting(key="base_currency", value=json.dumps("USD")))
    seed(factory)
    mk = market()
    svc = service(factory, mk)
    run(svc.refresh(TODAY))
    first = [r for r in mk.requests if r.url.host == "data-api.ecb.europa.eu"]
    # some days before the first movement, so that it has a rate even on a holiday
    assert first[0].url.params["startPeriod"] == (FIRST - timedelta(days=10)).isoformat()
    mk.requests.clear()
    mk.fx["USD"][date(2025, 12, 30)] = D("1.2")
    run(svc.refresh(TODAY))
    second = [r for r in mk.requests if r.url.host == "data-api.ecb.europa.eu"]
    assert date.fromisoformat(second[0].url.params["startPeriod"]) >= TODAY - timedelta(days=11)
    with factory() as s:
        assert s.get(m.FxRate, ("USD", date(2025, 12, 30))).per_eur == D("1.2")  # type: ignore[union-attr]


def test_csv_rejects_future_dates_and_ambiguous_tickers(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        for n in (1, 2):
            s.add(
                m.Instrument(
                    ticker="QZDUP",
                    name=f"Invented {n}",
                    kind="stock",
                    asset_class="equity",
                    currency="EUR",
                    exchange_mic="XQZ" + str(n),
                )
            )
        s.add(
            m.Instrument(
                isin=ISIN_FUND, name="Invented", kind="fund", asset_class="equity", currency="EUR"
            )
        )
    imp = PriceCsvImporter(factory, today=lambda: TODAY)
    data = (
        "instrument;date;price;currency\n"
        f"{ISIN_FUND};2026-01-01;10;EUR\n"
        f"{ISIN_FUND};1899-12-31;10;EUR\n"
        "QZDUP;2025-12-01;10;EUR\n"
    ).encode()
    pv = imp.preview(data, "p.csv", ADMIN)
    assert [i.code for i in pv.issues] == ["E_DATE_RANGE", "E_DATE_RANGE", "E_INSTRUMENT_AMBIGUOUS"]
    assert not pv.can_commit
    imp.discard(pv.batch_id, ADMIN)
    with factory() as s:
        assert s.get(m.ImportBatch, pv.batch_id).status == m.BatchStatus.DISCARDED  # type: ignore[union-attr]


def test_new_symbol_far_from_the_old_prices_needs_review(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()
    mk.eodhd["QZFIC0000014.OTHER"] = Series(
        "EUR", {d: v * 3 for d, v in SERIES.items()}, isin=ISIN_FUND
    )
    svc = service(factory, mk)
    svc.set_manual(ids["fund"], date(2025, 10, 31), D("20"), ADMIN)  # another source's price
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1)
    run(svc.refresh(TODAY))
    svc._today = lambda: TODAY + timedelta(days=1)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.OTHER", 1)
    assert set(prices(factory, ids["fund"])) == {date(2025, 10, 31)}  # old symbol's are gone
    run(svc.refresh(TODAY + timedelta(days=1)))
    got = {d: p for d, p in prices(factory, ids["fund"]).items() if p.provider == "eodhd"}
    assert got
    assert all(p.needs_review for p in got.values())


def test_a_directory_as_time_zone_falls_back_to_utc(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        s.add(m.Setting(key="timezone", value=json.dumps("Europe")))
    with factory() as s:
        assert str(cfg.zone(s)) == "UTC"


def test_resolve_turns_unexpected_errors_into_a_closed_code(
    factory: sessionmaker[Session],
) -> None:
    ids = seed(factory)
    enable(factory, "yahoo")
    mk = market()
    mk.override = lambda r: httpx.Response(200, json={"quotes": "not a list"})
    svc = service(factory, mk)
    with pytest.raises(ServiceError) as e:
        run(svc.resolve_source(ids["etf"], "yahoo", ADMIN))
    assert e.value.code.startswith("E_PROVIDER_")
