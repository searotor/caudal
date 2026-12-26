"""The `daily_account_value` / `daily_flow` cache in the database (SPEC 5.9): filled lazily and
by the daily job, invalidated from the earliest affected date, and equal to the computation from
the ledger. Invented data only."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.api.summary import SummaryService
from app.cashflow.service import CashflowService
from app.core.calc.cache import AccountDayRow
from app.core.calc.model import FxMissing
from app.core.types import SYSTEM_ACTOR, Actor, MovementType, Role, Scope, ScopeKind
from app.db import models as m
from app.db import value_cache
from app.db.repository import SqlLedgerRepository
from app.db.value_cache import DailyValueCache
from app.imports.manual import ManualMovements, MovementInput
from tests.db import factories as f

D = Decimal
T = MovementType
ADMIN = Actor(kind="user", id="1", role=Role.ADMIN)
DAY0 = date(2024, 1, 1)
TODAY = date(2024, 3, 31)
HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)
TWR_TOLERANCE = D("1e-6")


def _world(factory: sessionmaker[Session]) -> dict[str, int]:
    """Current account C, brokerage S settled in C, fund account F (no cash); fund X held in S
    and F, fund Y only in F (no price: valued at its implicit price)."""
    with factory.begin() as s:
        bank = f.institution(s)
        c = f.account(s, bank, "C")
        sec = f.account(s, bank, "S", type=m.AccountType.BROKERAGE, cash_tracking=False)
        sec.settlement_account_id = c.id
        fund = f.account(s, bank, "F", type=m.AccountType.FUND_ACCOUNT, cash_tracking=False)
        x = f.instrument(s, "X", isin="QZ0000000001")
        y = f.instrument(s, "Y", isin="QZ0000000019")
        f.movement(s, c, trade_date=DAY0, amount=D("5000.00"))
        f.movement(
            s, sec, type=T.BUY, trade_date=date(2024, 1, 10), amount=D("-1000.00"),
            instrument_id=x.id, units=D("100"), price=D("10"),
        )  # fmt: skip
        f.movement(
            s, fund, type=T.BUY, trade_date=date(2024, 2, 1), amount=D("-550.00"),
            instrument_id=x.id, units=D("50"), price=D("11"),
        )  # fmt: skip
        f.movement(
            s, fund, type=T.BUY, trade_date=date(2024, 2, 5), amount=D("-300.00"),
            instrument_id=y.id, units=D("30"), price=D("10"),
        )  # fmt: skip
        f.movement(s, c, type=T.WITHDRAWAL, trade_date=date(2024, 3, 1), amount=D("-200.00"))
        day = date(2024, 1, 10)
        price = D("10")
        while day <= TODAY:
            if day.weekday() < 5:
                s.add(
                    m.Price(
                        instrument_id=x.id, on_date=day, price=price, currency="EUR",
                        source=m.PriceSourceKind.MANUAL,
                    )
                )  # fmt: skip
                price += D("0.03")
            day += timedelta(days=1)
        return {"C": c.id, "S": sec.id, "F": fund.id, "X": x.id, "Y": y.id}


def _rows(factory: sessionmaker[Session]) -> dict[tuple[int, date], tuple[Decimal, Decimal, int]]:
    with factory() as s:
        return {
            (r.account_id, r.on_date): (r.value_base, r.cost_base, r.flags)
            for r in s.scalars(select(m.DailyAccountValue))
        }


def _flows(factory: sessionmaker[Session]) -> set[tuple[date, int | None, int | None, Decimal]]:
    with factory() as s:
        return {
            (r.on_date, r.from_account_id, r.to_account_id, r.value_base)
            for r in s.scalars(select(m.DailyFlow))
        }


def _rebuilt(factory: sessionmaker[Session], today: date = TODAY) -> dict[Any, Any]:
    """What a cache built from nothing holds (the reference after an invalidation)."""
    SqlLedgerRepository(factory).clear_cache()
    DailyValueCache(factory).refresh(today)
    return _rows(factory)


def _summary(factory: sessionmaker[Session], *, cache: bool) -> dict[str, Any]:
    cashflow = CashflowService(factory, today=lambda: TODAY)
    service = SummaryService(factory, cashflow, today=lambda: TODAY, use_daily_cache=cache)
    return service.summary(SYSTEM_ACTOR)


def test_filled_lazily_once_and_reused(factory: sessionmaker[Session]) -> None:
    ids = _world(factory)
    cache = DailyValueCache(factory)
    _ledger, calc = cache.calculator(TODAY)
    rows = _rows(factory)
    days = {ids["C"]: DAY0, ids["S"]: date(2024, 1, 10), ids["F"]: date(2024, 2, 1)}
    assert len(rows) == sum((TODAY - first).days + 1 for first in days.values())
    for account_id, first in days.items():
        assert (account_id, first - timedelta(days=1)) not in rows
        assert (account_id, TODAY) in rows
    # Contribution into C (EXTERIOR -> C), purchase S (C -> S), F from EXTERIOR, withdrawal.
    assert {(d, a, b) for d, a, b, _v in _flows(factory)} == {
        (DAY0, None, ids["C"]),
        (date(2024, 1, 10), ids["C"], ids["S"]),
        (date(2024, 2, 1), None, ids["F"]),
        (date(2024, 2, 5), None, ids["F"]),
        (date(2024, 3, 1), ids["C"], None),
    }
    # The installed rows serve the daily series.
    assert calc.daily(HOUSEHOLD, TODAY, TODAY)[0].value == sum(
        (v for (_a, d), (v, _c, _f) in rows.items() if d == TODAY), D(0)
    )
    # Second time: nothing to do, nothing written.
    assert cache.refresh(TODAY) == 0
    assert _rows(factory) == rows
    # A new day: one row per account.
    assert cache.refresh(TODAY + timedelta(days=1)) == 3


def test_cached_summary_equals_the_uncached_one(factory: sessionmaker[Session]) -> None:
    _world(factory)
    plain = _summary(factory, cache=False)
    assert _rows(factory) == {}  # the uncached path writes nothing
    cached = _summary(factory, cache=True)
    assert _rows(factory)
    again = _summary(factory, cache=True)  # read from the rows, no refresh
    for result in (cached, again):
        _assert_same_summary(plain, result)
    # SPEC 10: XIRR only since inception; an annualised rate of a day, a month or the year to
    # date is not shown (it was about +99 999 % for one day, see tests/core).
    for name in ("day", "month", "ytd"):
        assert plain["periods"][name]["xirr"] is None, name


def _close_rate(a: Decimal | None, b: Decimal | None) -> bool:
    return a == b if a is None or b is None else abs(a - b) < TWR_TOLERANCE


def _assert_same_summary(plain: dict[str, Any], cached: dict[str, Any]) -> None:
    """Every figure identical but the TWR: only the daily values come from the rows, rounded to
    4 decimals (SPEC 4.1); start and end values, flows and so XIRR are exact. The TWR agrees to
    1e-6 (0.0001 percentage points; the demo's inception TWR differs by about 9e-9: the first
    days, with small values, weigh the rounding most)."""
    for name, period in plain["periods"].items():
        other = cached["periods"][name]
        assert {k: v for k, v in period.items() if k != "twr"} == {
            k: v for k, v in other.items() if k != "twr"
        }, name
        assert _close_rate(period["twr"], other["twr"]), name
    for account_id, figures in plain["accounts"].items():
        other = cached["accounts"][account_id]
        assert {k: v for k, v in figures.items() if k != "twr_ytd"} == {
            k: v for k, v in other.items() if k != "twr_ytd"
        }
        assert _close_rate(figures["twr_ytd"], other["twr_ytd"])
    rest = ("periods", "accounts")
    assert {k: v for k, v in plain.items() if k not in rest} == {
        k: v for k, v in cached.items() if k not in rest
    }


def test_editing_an_old_movement_changes_the_values_from_its_date(
    factory: sessionmaker[Session],
) -> None:
    ids = _world(factory)
    DailyValueCache(factory).refresh(TODAY)
    before = _rows(factory)
    with factory() as s:
        buy = s.scalar(
            select(m.Movement).where(m.Movement.account_id == ids["S"], m.Movement.type == T.BUY)
        )
        assert buy is not None
        buy_id = buy.id
    when = date(2024, 1, 10)
    ManualMovements(factory, today=lambda: TODAY).update(
        buy_id,
        MovementInput(
            account_id=ids["S"],
            type=T.BUY,
            trade_date=when,
            amount=D("-1200.00"),
            instrument_id=ids["X"],
            units=D("120"),
            price=D("10"),
        ),
        ADMIN,
    )
    left = _rows(factory)
    # Rows before the edit stay; from its date they are gone for S, its settlement account C
    # and F (it holds X too).
    assert all(day < when for (_a, day) in left)
    assert all(left[k] == before[k] for k in left)
    assert {(a, d) for (a, d) in before if d < when} == set(left)
    # Refilled lazily: equal to a cache rebuilt from nothing, and different from before.
    _ledger, _calc = DailyValueCache(factory).calculator(TODAY)
    refilled = _rows(factory)
    assert refilled[(ids["S"], TODAY)] != before[(ids["S"], TODAY)]
    assert refilled[(ids["C"], when)] != before[(ids["C"], when)]
    assert refilled == _rebuilt(factory)


def test_a_movement_of_an_instrument_invalidates_every_holder(
    factory: sessionmaker[Session],
) -> None:
    """Y has no price: F values it at the implicit price of the last movement of Y (SPEC 5.3).
    A purchase of Y in S at another price changes F's value; deleting it changes it back."""
    ids = _world(factory)
    manual = ManualMovements(factory, today=lambda: TODAY)
    DailyValueCache(factory).refresh(TODAY)
    when = date(2024, 3, 10)
    new_id = manual.create(
        MovementInput(
            account_id=ids["S"],
            type=T.BUY,
            trade_date=when,
            amount=D("-120.00"),
            instrument_id=ids["Y"],
            units=D("10"),
            price=D("12"),
        ),
        ADMIN,
    )
    left = _rows(factory)
    assert (ids["F"], when - timedelta(days=1)) in left
    assert (ids["F"], when) not in left  # F holds Y: invalidated with S
    DailyValueCache(factory).refresh(TODAY)
    with_buy = _rows(factory)
    assert with_buy[(ids["F"], when)][0] == with_buy[(ids["F"], when - timedelta(days=1))][0] + (
        D("60.00")  # 30 u of Y now at 12.00 instead of 10.00
    )
    assert with_buy == _rebuilt(factory)
    manual.delete(new_id, ADMIN)  # S has no Y left: the instrument is passed explicitly
    assert (ids["F"], when) not in _rows(factory)
    DailyValueCache(factory).refresh(TODAY)
    assert _rows(factory) == _rebuilt(factory)


def test_a_new_day_brings_a_transfer_paired_with_a_cached_day(
    factory: sessionmaker[Session],
) -> None:
    """A paired cash transfer C -> V leaves on 2024-04-02 and arrives (future-dated) on
    2024-04-05. Cached up to 2024-04-03 the departure was unpaired (value out to EXTERIOR,
    flagged); on 2024-04-05 the days from the departure are recomputed (value in transit)."""
    ids = _world(factory)
    with factory.begin() as s:
        bank = s.scalar(select(m.Institution))
        assert bank is not None
        v = f.account(s, bank, "V", type=m.AccountType.SAVINGS)
        c = s.get(m.Account, ids["C"])
        assert c is not None
        out = f.movement(s, c, type=T.TRANSFER_OUT, trade_date=date(2024, 4, 2), amount=D("-100"))
        inn = f.movement(s, v, type=T.TRANSFER_IN, trade_date=date(2024, 4, 5), amount=D("100"))
        out.transfer_peer_id, inn.transfer_peer_id = inn.id, out.id
    cache = DailyValueCache(factory)
    cache.refresh(date(2024, 4, 3))
    stale = _rows(factory)[(ids["C"], date(2024, 4, 2))]
    assert stale[2] != 0  # unpaired_transfer
    _ledger, calc = cache.calculator(date(2024, 4, 5))
    rows = _rows(factory)
    assert rows[(ids["C"], date(2024, 4, 2))][2] == 0
    assert rows == _rebuilt(factory, date(2024, 4, 5))
    assert calc.daily(HOUSEHOLD, date(2024, 4, 2), date(2024, 4, 5)) == DailyValueCache(
        factory
    ).calculator(date(2024, 4, 5), use_cache=False)[1].daily(
        HOUSEHOLD, date(2024, 4, 2), date(2024, 4, 5)
    )


def test_clear_cache_and_the_wipe_order(factory: sessionmaker[Session]) -> None:
    _world(factory)
    DailyValueCache(factory).refresh(TODAY)
    assert _rows(factory)
    assert _flows(factory)
    SqlLedgerRepository(factory).clear_cache()
    assert not _rows(factory)
    assert not _flows(factory)


def test_without_the_cache_when_it_cannot_be_filled(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure while filling (here a missing exchange rate) leaves the cache untouched and
    returns the calculator that values every pocket: the figures are the same, only slower."""
    _world(factory)

    def fail(*_a: Any, **_k: Any) -> list[AccountDayRow]:
        raise FxMissing("E_FX_MISSING")

    monkeypatch.setattr(value_cache, "account_rows_in", fail)
    _ledger, calc = DailyValueCache(factory).calculator(TODAY)
    assert _rows(factory) == {}
    assert calc.daily(HOUSEHOLD, TODAY, TODAY)[0].value > 0
    # Incomplete rows written behind the cache's back are refused, not used.
    monkeypatch.undo()
    DailyValueCache(factory).refresh(TODAY)
    with factory.begin() as s:
        s.execute(
            delete(m.DailyAccountValue).where(m.DailyAccountValue.on_date == date(2024, 2, 1))
        )
    _ledger, calc = DailyValueCache(factory).calculator(TODAY)
    with factory() as s:
        n = s.scalar(select(func.count()).select_from(m.DailyAccountValue))
    assert n == len(_rebuilt(factory))  # the hole was detected and the accounts rebuilt


def test_inside_a_write_session_the_cache_is_not_filled(factory: sessionmaker[Session]) -> None:
    """A second writer in the same thread would wait for its own lock: fall back instead."""
    _world(factory)
    with factory.begin():
        _ledger, calc = DailyValueCache(factory).calculator(TODAY)
    assert _rows(factory) == {}
    assert calc.daily(HOUSEHOLD, TODAY, TODAY)[0].value > 0
