"""The overview that uses the ledger of the Summary says the same as each snapshot by itself.

The oracle is the one of ``test_overview_queries``: a ledger read for each snapshot, cut at its
date. Invented data.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import delete, select, update

from app.api.summary import SummaryService
from app.cashflow.service import CashflowService
from app.core.calc.cashflow import add_months, month_start
from app.core.calc.model import DeclaredSnapshot, FxMissing, ReconciliationReport
from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.imports.reconciliation import (
    TOLERANCES,
    Reconciler,
    _Books,
    _compare,
    _HouseholdBooks,
    _typed_cash,
    load_declared,
)
from tests.golden.households import _group
from tests.imports.recon_support import MT, add, extend_seed, pair, snapshot, truthful_ledger
from tests.imports.service_support import Env, make_env
from tests.imports.test_overview_queries import (
    START,
    _alone,
    _declare,
    _history,
    _status,
    statements,
)

D = Decimal
LAST = START + timedelta(days=61)  # the latest date of a snapshot of `_declare`


def _summary(env: Env, today: date) -> SummaryService:
    return SummaryService(
        env.factory, CashflowService(env.factory, today=lambda: today), today=lambda: today
    )


def _sharing(env: Env, today: date) -> Reconciler:
    reconciler = Reconciler(env.factory)
    reconciler.household = _summary(env, today).household
    return reconciler


def _securities(env: Env, ids: dict[str, int], rng: random.Random) -> None:
    """Sales (some of more than there is), switches between accounts and a second fund."""
    funds = [ids["funds"], ids["funds2"]]
    for n in range(rng.randrange(0, 6)):
        account = rng.choice(funds)
        instrument = rng.choice([ids["fa"], ids["fc"]])
        on = START + timedelta(days=rng.randrange(60))
        units = D(rng.randrange(1, 4))
        if rng.random() < 0.4:
            add(env, account=account, instrument=instrument, type=MT.SELL, day=on,
                units=-units, amount=D(8), seq=70 + n)  # fmt: skip
            continue
        out = add(env, account=account, instrument=instrument, type=MT.TRANSFER_OUT, day=on,
                  units=-units, seq=70 + n)  # fmt: skip
        inn = add(env, account=funds[1 - funds.index(account)], instrument=instrument,
                  type=MT.TRANSFER_IN, day=on + timedelta(days=rng.randrange(5)), units=units,
                  seq=70 + n)  # fmt: skip
        if rng.random() < 0.7:
            pair(env, out, inn)


def _switch(env: Env, account: int, other: int, instruments: tuple[int, int], out: tuple[date, int],
            ins: list[tuple[date, int]]) -> None:  # fmt: skip
    """An applied group: one way out of a fund and several into another, of another account."""
    single = add(env, account=account, instrument=instruments[0], type=MT.TRANSFER_OUT,
                 day=out[0], units=D(-out[1]), seq=80)  # fmt: skip
    many = [
        [add(env, account=other, instrument=instruments[1], type=MT.TRANSFER_IN, day=day,
             units=D(units), seq=81 + n), "1"]
        for n, (day, units) in enumerate(ins)
    ]  # fmt: skip
    with env.factory.begin() as s:
        _group(s, {"single": single, "own": "2", "many": many, "residual": "0"})


def _split(env: Env, account: int, instrument: int, day: date, to: int) -> None:
    with env.factory.begin() as s:
        s.add(
            m.Movement(
                account_id=account, instrument_id=instrument, type=MT.SPLIT, trade_date=day, seq=0,
                amount=D(0), currency="EUR", split_from=1, split_to=to,
                origin=m.MovementOrigin.MANUAL,
            )
        )  # fmt: skip


def _groups_and_splits(env: Env, ids: dict[str, int], rng: random.Random) -> None:
    """Groups with more units than there are, or with a part after a snapshot; splits that the
    two accounts may record in a different way."""
    funds = [ids["funds"], ids["funds2"]]
    if rng.random() < 0.6:
        account = rng.choice(funds)
        on = START + timedelta(days=rng.randrange(10, 55))
        days = [on + timedelta(days=rng.randrange(0, 12)) for _ in range(2)]
        _switch(env, account, funds[1 - funds.index(account)], (ids["fa"], ids["fc"]),
                (on, rng.randrange(1, 6)), [(day, rng.randrange(1, 4)) for day in days])  # fmt: skip
    on = START + timedelta(days=rng.randrange(60))
    for account in funds:
        if rng.random() < 0.3:
            _split(env, account, ids["fa"], on, rng.choice([2, 2, 3]))


def _deposit(env: Env, ids: dict[str, int], rng: random.Random) -> None:
    """A deposit that may close after the date of a snapshot, with value dates of its own."""
    opened = START + timedelta(days=rng.randrange(40))
    closed = opened + timedelta(days=rng.randrange(5, 30))
    first = add(env, account=ids["cash"], type=MT.WITHDRAWAL, day=opened, amount=D(-30), seq=90)
    last = add(env, account=ids["cash"], type=MT.CONTRIBUTION, day=closed, amount=D(31), seq=91)
    with env.factory.begin() as s:
        for movement_id in (first, last):
            row = s.get_one(m.Movement, movement_id)
            row.value_date = row.trade_date + timedelta(days=rng.randrange(-3, 4))
        s.add(
            m.Deposit(
                account_id=ids["cash"],
                open_movement_id=first,
                close_movement_id=last if rng.random() < 0.8 else None,
                currency="EUR",
                principal=D(30),
                created_by="test",
                opened_on=opened,
                matures_on=closed,
            )
        )


@pytest.fixture(scope="module")
def book(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Env, dict[str, int]]]:
    folder: Path = tmp_path_factory.mktemp("household")
    for env in make_env(folder):
        yield env, extend_seed(env)


def _together(
    books: _Books | _HouseholdBooks, declared: DeclaredSnapshot, snap: m.PositionSnapshot
) -> ReconciliationReport:
    report = _compare(*books.by_movement_date(declared), declared, TOLERANCES)
    return _typed_cash(declared, snap, report, TOLERANCES, lambda: books.by_value_date(declared))


@settings(max_examples=60, deadline=None)
@given(seed=st.integers(0, 2**32), foreign=st.booleans(), beyond=st.integers(-25, 25))
def test_the_ledger_of_the_summary_gives_every_report(
    book: tuple[Env, dict[str, int]], seed: int, foreign: bool, beyond: int
) -> None:
    env, ids = book
    with env.factory.begin() as s:
        s.execute(delete(m.PositionSnapshot))
        s.execute(delete(m.MovementMatchLeg))
        s.execute(delete(m.MovementMatch))
        s.execute(delete(m.Deposit))
        s.execute(update(m.Movement).values(transfer_peer_id=None))
        s.execute(delete(m.Movement))
    rng = random.Random(seed)
    _history(env, ids, rng, ["EUR", "EUR", "EUR", "USD"] if foreign else ["EUR"])
    _securities(env, ids, rng)
    _groups_and_splits(env, ids, rng)
    _deposit(env, ids, rng)
    made = _declare(env, ids, rng)
    # a balance next to zero, before the first movement of the account: there is no pocket yet
    made.append(snapshot(env, ids["cash2"], [{"value": D("0.01")}], as_of=START))
    today = LAST + timedelta(days=beyond)  # movements after the snapshots, or snapshots after today

    reconciler = _sharing(env, today)
    for status in reconciler.overview():
        assert (status.status, status.diff_lines) == _status(env, status.snapshot_id)

    with env.factory() as session:
        found = [load_declared(session, i) for i in made]
        until = max(declared.as_of for declared, _ in found)
        assert reconciler.household is not None
        household = reconciler.household(until)
        if household is None:
            assert foreign or today < until
            return
        books = reconciler._books(session, until, (until, household))
        found.sort(key=lambda x: x[0].as_of, reverse=True)  # as the overview asks for them
        for declared, snap in found:
            try:
                expected = _alone(env, snap.id)
            except FxMissing:  # then the overview says so of this snapshot
                assert foreign
                with pytest.raises(FxMissing):
                    _together(books, declared, snap)
            else:
                assert _together(books, declared, snap) == expected


def test_the_household_by_movement_date_is_the_one_that_would_be_read(env: Env) -> None:
    ids = extend_seed(env)
    truthful_ledger(env, ids)
    repo = SqlLedgerRepository(env.factory)
    until = date(2024, 2, 1)
    with env.factory() as session:
        household = repo.load(until, session=session)
        assert repo.by_movement_date(household, until, session=session) is household
    with env.factory.begin() as s:
        rows = {x.trade_date: x for x in s.scalars(select(m.Movement)) if x.instrument_id is None}
        rows[date(2024, 1, 2)].value_date = date(2024, 1, 5)
        rows[date(2024, 1, 20)].value_date = date(2024, 2, 5)  # not in the ledger by value date
    add(env, account=ids["cash"], type=MT.CONTRIBUTION, day=date(2024, 2, 3), amount=D("9"))
    with env.factory.begin() as s:  # in the ledger by value date only
        s.scalars(select(m.Movement).where(m.Movement.amount == D("9"))).one().value_date = until
    # opened before the date by value date and after it by movement date
    opened = add(env, account=ids["cash"], type=MT.WITHDRAWAL, day=date(2024, 2, 4), amount=D("-8"))
    with env.factory.begin() as s:
        s.get_one(m.Movement, opened).value_date = date(2024, 1, 30)
        s.add(
            m.Deposit(
                account_id=ids["cash"],
                open_movement_id=opened,
                currency="EUR",
                principal=D(8),
                created_by="test",
                opened_on=date(2024, 1, 30),
                matures_on=date(2024, 6, 30),
            )
        )
    with env.factory() as session:
        household = repo.load(until, session=session)
        moved = repo.by_movement_date(household, until, session=session)
        plain = repo.load(until, session=session, dates="movement")
    assert moved.movements == plain.movements
    assert moved.deposits == plain.deposits
    assert household.deposits != plain.deposits
    assert household.movements != plain.movements


def _both_ways(env: Env, today: date) -> list[str]:
    """The statuses, which have to be those of each account read by itself."""
    found = _sharing(env, today).overview()
    assert found == Reconciler(env.factory).overview()
    return [x.status for x in found]


def test_two_accounts_that_record_different_splits_do_not_spoil_each_other(env: Env) -> None:
    ids = extend_seed(env)
    for account, to in ((ids["funds"], 2), (ids["funds2"], 3)):
        add(env, account=account, instrument=ids["fa"], type=MT.BUY, day=date(2024, 1, 2),
            units=D(10), amount=D(-10))  # fmt: skip
        _split(env, account, ids["fa"], date(2024, 2, 1), to)
        snapshot(env, account, [{"instrument": ids["fa"], "units": D(10 * to)}])
    assert _both_ways(env, date(2024, 3, 15)) == ["ok", "ok"]


def test_a_group_that_ends_after_the_snapshot_counts_as_on_that_day(env: Env) -> None:
    """The way out has too few units: today the whole group fails, on the day it was not one."""
    ids = extend_seed(env)
    add(env, account=ids["funds"], instrument=ids["fa"], type=MT.BUY, day=date(2024, 1, 2),
        units=D(5), amount=D(-10))  # fmt: skip
    _switch(env, ids["funds"], ids["funds2"], (ids["fa"], ids["fc"]), (date(2024, 2, 20), 10),
            [(date(2024, 2, 25), 4), (date(2024, 3, 5), 6)])  # fmt: skip
    snapshot(env, ids["funds2"], [{"instrument": ids["fc"], "units": D(4)}])
    assert _both_ways(env, date(2024, 3, 15)) == _both_ways(env, date(2024, 3, 1))


def test_a_rate_missing_only_by_movement_date_leaves_the_others_compared(env: Env) -> None:
    ids = extend_seed(env)
    truthful_ledger(env, ids)
    with env.factory.begin() as s:
        s.execute(delete(m.FxRate).where(m.FxRate.currency == "USD"))
        s.add(m.FxRate(currency="USD", on_date=date(2024, 2, 9), per_eur=D(1), source="ecb"))
    foreign = add(env, account=ids["cash2"], type=MT.CONTRIBUTION, day=date(2024, 2, 5),
                  amount=D(1), currency="USD")  # fmt: skip
    with env.factory.begin() as s:
        s.get_one(m.Movement, foreign).value_date = date(2024, 2, 9)
    snapshot(env, ids["funds"], [{"instrument": ids["fa"], "units": D(10)}])
    snapshot(env, ids["cash2"], [{"value": D(200)}])
    assert _summary(env, date(2024, 3, 15)).household(date(2024, 3, 1)) is not None
    assert "fx_missing" in _both_ways(env, date(2024, 3, 15))


def test_one_account_does_not_ask_for_the_household(env: Env) -> None:
    ids = extend_seed(env)
    truthful_ledger(env, ids)
    snapshot(env, ids["cash"], [{"value": D(750)}])
    reconciler = Reconciler(env.factory)
    reconciler.household = lambda _until: pytest.fail("asked")
    assert [x.status for x in reconciler.overview([ids["cash"]])] == ["ok"]


def test_the_household_is_asked_for_without_holding_a_connection(env: Env) -> None:
    """Who waits for a computation with a connection may leave none for the computation."""
    ids = extend_seed(env)
    truthful_ledger(env, ids)
    snapshot(env, ids["cash"], [{"value": D(750)}])
    summary = _summary(env, date(2024, 3, 15))
    held: list[int] = []

    def asked(until: date) -> object:
        held.append(env.engine.pool.checkedout())  # type: ignore[attr-defined]
        return summary.household(until)

    reconciler = Reconciler(env.factory)
    reconciler.household = asked  # type: ignore[assignment]
    assert [x.status for x in reconciler.overview()] == ["ok"]
    assert held == [0]


def test_after_the_summary_the_overview_reads_no_history(env: Env) -> None:
    ids = extend_seed(env)
    truthful_ledger(env, ids)
    snapshot(env, ids["cash"], [{"value": D("1")}])
    snapshot(
        env, ids["funds"], [{"instrument": ids["fc"], "units": D("1")}], as_of=date(2024, 2, 5)
    )
    summary = _summary(env, date(2024, 3, 15))
    reconciler = Reconciler(env.factory)
    reconciler.household = summary.household
    summary.engine(SYSTEM_ACTOR)  # fills the daily values, a write
    summary.engine(SYSTEM_ACTOR)
    with statements(env) as ran:
        reconciler.overview()
    assert not [text for text in ran if "movement.seq" in text or "FROM price" in text]
    add(env, account=ids["cash"], type=MT.WITHDRAWAL, day=date(2024, 2, 2), amount=D("-749"))
    assert reconciler.overview()[0].status == "ok"  # 750 - 749: a write is seen at once


def test_the_savings_of_the_summary_are_those_of_each_month(env: Env) -> None:
    ids = extend_seed(env)
    truthful_ledger(env, ids)
    today = date(2024, 2, 15)
    service = CashflowService(env.factory, today=lambda: today)
    ledger = SqlLedgerRepository(env.factory).load(today)
    month = month_start(today)
    last, report, series = service.recent(SYSTEM_ACTOR, month, months=6, ledger=ledger)
    before = service.month(add_months(month, -1), SYSTEM_ACTOR)
    assert (last.stats, last.rolling12, last.first_month) == (
        before.stats, before.rolling12, before.first_month,
    )  # fmt: skip
    assert (report, series) == service.trend(SYSTEM_ACTOR, month, months=6, ledger=ledger)
