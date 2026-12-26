"""Small daily budgets (SPEC 7.5): the stalest instrument first, back-filled history after older
movements are imported, and the one-off history of instruments no longer held."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session, sessionmaker

from app.core.types import MovementType
from app.db import models as m
from tests.prices.test_service import (
    ADMIN,
    DAYS,
    FIRST,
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


def _buy(
    factory: sessionmaker[Session], account: int, instrument: int, on: date, units: str
) -> None:
    with factory.begin() as s:
        s.add(
            m.Movement(
                account_id=account,
                instrument_id=instrument,
                type=MovementType.BUY if D(units) > 0 else MovementType.SELL,
                trade_date=on,
                units=D(units),
                amount=D("-100") if D(units) > 0 else D("100"),
                currency="EUR",
                origin=m.MovementOrigin.MANUAL,
            )
        )


def test_the_stalest_instrument_goes_first(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    _buy(factory, ids["account"], ids["etf"], FIRST, "1")  # both held; the fund is worth more
    enable(factory, "eodhd")
    svc = service(factory, market())
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    confirm(svc, ids["etf"], "eodhd", "QZFIC0000113.XETRA", 1, ADMIN)
    with factory.begin() as s:  # the fund has a recent price, the ETF an old one
        s.add(
            m.Price(
                instrument_id=ids["fund"],
                on_date=TODAY,
                price=D("30"),
                currency="EUR",
                source=m.PriceSourceKind.PROVIDER,
                provider="eodhd",
            )
        )
        s.add(
            m.Price(
                instrument_id=ids["etf"],
                on_date=FIRST,
                price=D("20"),
                currency="EUR",
                source=m.PriceSourceKind.PROVIDER,
                provider="eodhd",
            )
        )
    order = [i for i, *_ in svc._plan(TODAY, None)]
    assert order == [ids["etf"], ids["fund"]]


def test_older_movements_complete_the_history(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()
    svc = service(factory, mk)
    late = DAYS[20]
    with factory.begin() as s:  # an earlier download stored prices from `late` on only
        for d in DAYS[20:]:
            s.add(
                m.Price(
                    instrument_id=ids["fund"],
                    on_date=d,
                    price=D("20"),
                    currency="EUR",
                    source=m.PriceSourceKind.PROVIDER,
                    provider="eodhd",
                )
            )
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    assert svc._range_start(ids["fund"], "eodhd", FIRST) == FIRST
    run(svc.refresh(TODAY))
    have = prices(factory, ids["fund"])
    assert all(d in have for d in DAYS if d < late)  # the missing days came in that request
    assert mk.count("eodhd.com") == 1


def test_no_backfill_when_the_history_already_starts_at_the_first_movement(
    factory: sessionmaker[Session],
) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    svc = service(factory, market())
    with factory.begin() as s:
        for d in DAYS:
            s.add(
                m.Price(
                    instrument_id=ids["fund"],
                    on_date=d,
                    price=D("20"),
                    currency="EUR",
                    source=m.PriceSourceKind.PROVIDER,
                    provider="eodhd",
                )
            )
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    assert svc._range_start(ids["fund"], "eodhd", FIRST) > FIRST


def test_history_asks_the_instruments_no_longer_held(factory: sessionmaker[Session]) -> None:
    ids = seed(factory, held=False)
    sold_on = DAYS[10]
    _buy(factory, ids["account"], ids["fund"], FIRST, "5")
    _buy(factory, ids["account"], ids["fund"], sold_on, "-5")
    enable(factory, "eodhd")
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    run(svc.refresh(TODAY))
    assert mk.count("eodhd.com") == 0  # the daily run still asks nothing for it (PRE-I3)
    report = run(svc.refresh_now(TODAY, history=True))
    assert report.instruments == 1
    have = prices(factory, ids["fund"])
    assert min(have) == FIRST
    asked = str(mk.requests[-1].url)
    assert "from=2025-01-01" in asked
    assert "to=2025-12-31" in asked
    assert sold_on.isoformat() not in asked
    assert FIRST.isoformat() not in asked


def test_history_is_not_held_back_by_the_daily_run(factory: sessionmaker[Session]) -> None:
    ids = seed(factory)
    enable(factory, "eodhd")
    mk = market()
    svc = service(factory, mk)
    confirm(svc, ids["fund"], "eodhd", "QZFIC0000014.EUFUND", 1, ADMIN)
    run(svc.refresh(TODAY))
    run(svc.refresh(TODAY))
    assert mk.count("eodhd.com") == 1  # one request per instrument and day
    run(svc.refresh_now(TODAY, history=True))
    assert mk.count("eodhd.com") == 2  # the explicit history button asks again
