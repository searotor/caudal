"""The overview of the reconciliation reads each ledger once and says the same as one by one.

The oracle (``_alone``) is the plain way of 1.0.2: a ledger of its own for each snapshot and, for
a typed balance that differs, another one by value date. Invented data.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import delete, event, update

from app.core.calc import Calculator
from app.core.calc.model import FxMissing, ReconciliationReport
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.imports.reconciliation import (
    TOLERANCES,
    Reconciler,
    _Books,
    load_declared,
    run_reconcile,
)
from tests.imports.recon_support import MT, add, extend_seed, pair, snapshot, truthful_ledger
from tests.imports.service_support import Env, make_env

D = Decimal
START = date(2024, 1, 1)


@contextmanager
def statements(env: Env) -> Iterator[Counter[str]]:
    ran: Counter[str] = Counter()

    def counted(_c: object, _k: object, statement: str, *_rest: object) -> None:
        if not statement.startswith(("BEGIN", "PRAGMA")):
            ran[statement] += 1

    event.listen(env.engine, "before_cursor_execute", counted)
    try:
        yield ran
    finally:
        event.remove(env.engine, "before_cursor_execute", counted)


def _alone(env: Env, snapshot_id: int) -> ReconciliationReport:
    repo = SqlLedgerRepository(env.factory)
    with env.factory() as session:
        declared, snap = load_declared(session, snapshot_id)
        scope = frozenset({declared.account_id})
        extra = frozenset(x.instrument_id for x in declared.lines if x.instrument_id is not None)
        ledger = repo.load(declared.as_of, scope, extra_instruments=extra, dates="movement")
        report = run_reconcile(ledger, declared)
        off = [x for x in report.lines if x.instrument_id is None and x.status != "ok"]
        if snap.import_batch_id is not None or not off:
            return report
        valued = Calculator(repo.load(declared.as_of, scope))
        lines = []
        for x in report.lines:
            if x in off and x.declared_cash is not None and x.status != "missing_in_file":
                balance = valued.cash_balance(declared.account_id, x.currency, declared.as_of)
                if (
                    valued.has_cash_pocket(declared.account_id, x.currency)
                    and abs(x.declared_cash - balance) <= TOLERANCES.cash
                ):
                    x = replace(x, computed_cash=balance, status="ok", by_value_date=True)
            lines.append(x)
        return replace(report, lines=lines, ok=all(x.status == "ok" for x in lines))


def _status(env: Env, snapshot_id: int) -> tuple[str, int]:
    try:
        report = _alone(env, snapshot_id)
    except FxMissing:
        return "fx_missing", 0
    return "ok" if report.ok else "diff", sum(1 for x in report.lines if x.status != "ok")


def _history(env: Env, ids: dict[str, int], rng: random.Random, currencies: list[str]) -> None:
    """Movements of 60 days, some with a value date before or after; transfers link accounts."""
    cash = [ids["cash"], ids["cash2"]]

    def day() -> date:
        return START + timedelta(days=rng.randrange(60))

    for n in range(rng.randrange(4, 16)):
        account, amount = rng.choice(cash), D(rng.randrange(1, 40))
        kind = rng.choice([MT.CONTRIBUTION, MT.WITHDRAWAL, MT.INTEREST, MT.FEE, MT.TRANSFER_OUT])
        on = day()
        sign = 1 if kind in (MT.CONTRIBUTION, MT.INTEREST) else -1
        made = [add(env, account=account, type=kind, day=on, amount=sign * amount, seq=n,
                    currency=rng.choice(currencies))]  # fmt: skip
        if kind is MT.TRANSFER_OUT and rng.random() < 0.7:
            other = cash[1 - cash.index(account)]
            with env.factory() as s:
                currency = s.get_one(m.Movement, made[0]).currency
            later = on + timedelta(days=rng.randrange(4))
            made.append(add(env, account=other, type=MT.TRANSFER_IN, day=later, amount=amount,
                            seq=n, currency=currency))  # fmt: skip
            pair(env, made[0], made[1])
        for movement_id in made:
            if rng.random() < 0.5:
                apart = timedelta(days=rng.randrange(-9, 10))
                with env.factory.begin() as s:
                    row = s.get_one(m.Movement, movement_id)
                    row.value_date = row.trade_date + apart
    for n in range(rng.randrange(1, 4)):
        add(env, account=rng.choice([ids["funds"], ids["funds2"]]), instrument=ids["fa"],
            type=MT.BUY, day=day(), units=D(rng.randrange(1, 5)), amount=D(-10), seq=50 + n)  # fmt: skip


def _declare(env: Env, ids: dict[str, int], rng: random.Random) -> list[int]:
    """One or two snapshots of each account; the balance is often right by one of the dates."""
    repo = SqlLedgerRepository(env.factory)
    out = []
    dates = [START + timedelta(days=n) for n in rng.sample(range(20, 62), 2)]
    for account in (ids["cash"], ids["cash2"], ids["funds"], ids["funds2"]):
        for as_of in rng.sample(dates, rng.randrange(1, 3)):
            if account in (ids["funds"], ids["funds2"]):
                instrument = rng.choice([ids["fa"], ids["fa"], ids["fc"]])
                lines = [{"instrument": instrument, "units": D(rng.randrange(0, 5))}]
            else:
                basis = rng.choice(["movement", "value"])
                balance = D(7)
                if rng.random() < 0.8:
                    try:
                        ledger = repo.load(as_of, frozenset({account}), dates=basis)
                        balance = Calculator(ledger).cash_balance(account, "EUR", as_of)
                    except FxMissing:
                        pass
                lines = [{"value": balance}]
            out.append(snapshot(env, account, lines, as_of=as_of, complete=rng.random() < 0.5))
    return out


@settings(max_examples=30, deadline=None)
@given(seed=st.integers(0, 2**32), foreign=st.booleans())
def test_every_status_and_ledger_is_the_one_of_the_snapshot_alone(
    book: tuple[Env, dict[str, int]], seed: int, foreign: bool
) -> None:
    env, ids = book
    with env.factory.begin() as s:
        s.execute(delete(m.PositionSnapshot))
        s.execute(update(m.Movement).values(transfer_peer_id=None))
        s.execute(delete(m.Movement))
    rng = random.Random(seed)
    _history(env, ids, rng, ["EUR", "EUR", "EUR", "USD"] if foreign else ["EUR"])
    made = _declare(env, ids, rng)

    together = Reconciler(env.factory).overview()
    assert [x.account_id for x in together] == sorted({x.account_id for x in together})
    for status in together:
        assert (status.status, status.diff_lines) == _status(env, status.snapshot_id)
        assert Reconciler(env.factory).overview([status.account_id]) == [status]
    for snapshot_id in made:
        try:
            expected = _alone(env, snapshot_id)
        except FxMissing:
            with pytest.raises(FxMissing):
                Reconciler(env.factory).report(snapshot_id)
        else:
            assert Reconciler(env.factory).report(snapshot_id) == expected

    repo = SqlLedgerRepository(env.factory)
    with env.factory() as session:
        books = _Books(repo, session)
        found = [load_declared(session, i)[0] for i in made]
        for declared in sorted(found, key=lambda x: x.as_of, reverse=True):
            scope = frozenset({declared.account_id})
            for basis, get in (
                ("movement", books.by_movement_date),
                ("value", books.by_value_date),
            ):
                try:
                    built = get(declared)
                except FxMissing:
                    continue
                ledger = built[0] if isinstance(built, tuple) else built
                ledger = ledger._ledger if isinstance(ledger, Calculator) else ledger
                plain = repo.load(declared.as_of, scope, session=session, dates=basis)
                for name in ("movements", "accounts", "deposits", "transfer_groups"):
                    assert getattr(ledger, name) == getattr(plain, name), (basis, name)


@pytest.fixture(scope="module")
def book(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Env, dict[str, int]]]:
    folder: Path = tmp_path_factory.mktemp("overview")
    for env in make_env(folder):
        yield env, extend_seed(env)


def test_the_statements_do_not_grow_with_the_snapshots_of_linked_accounts(env: Env) -> None:
    ids = extend_seed(env)
    truthful_ledger(env, ids)
    snapshot(env, ids["cash"], [{"value": D("1")}])  # typed and wrong: asks by value date too
    with statements(env) as few:
        Reconciler(env.factory).overview()
    for n in range(12):
        with env.factory.begin() as s:
            other = m.Account(
                institution_id=1, name=f"Linked {n}", type=m.AccountType.SAVINGS, currency="EUR",
                cash_tracking=True, counts_as_liquidity=True,
            )  # fmt: skip
            s.add(other)
            s.flush()
            number = other.id
        day = date(2024, 1, 3)
        out = add(env, account=ids["cash"], type=MT.TRANSFER_OUT, day=day, amount=D("-1"), seq=n)
        inn = add(env, account=number, type=MT.TRANSFER_IN, day=day, amount=D("1"), seq=n)
        pair(env, out, inn)
        for k in range(40):
            add(env, account=number, type=MT.CONTRIBUTION, day=day, amount=D("1"), seq=k)
        snapshot(env, number, [{"value": D("9")}])
    with statements(env) as many:
        assert len(Reconciler(env.factory).overview()) == 13
    assert many.total() == few.total()
    assert max(many.values()) <= 3  # the three tolerances


def test_another_date_only_reads_its_deposits_and_the_value_dates(env: Env) -> None:
    ids = extend_seed(env)
    truthful_ledger(env, ids)
    snapshot(env, ids["cash"], [{"value": D("1")}])
    snapshot(env, ids["cash2"], [{"value": D("1")}])
    with statements(env) as same:
        Reconciler(env.factory).overview()
    snapshot(env, ids["cash2"], [{"value": D("1")}], as_of=date(2024, 3, 9))
    with statements(env) as apart:
        Reconciler(env.factory).overview()
    # the ledger of `cash` comes from the one of `cash2`, cut at its date
    assert apart.total() == same.total() + 2


def test_the_page_of_an_account_asks_for_each_ledger_once(env: Env) -> None:
    ids = extend_seed(env)
    truthful_ledger(env, ids)
    wrong = snapshot(env, ids["cash"], [{"value": D("1")}])
    reconciler = Reconciler(env.factory)
    with statements(env) as first:
        [status] = reconciler.overview([ids["cash"]])
    assert status.status == "diff"
    with statements(env) as second:
        assert not reconciler.report(wrong).ok
    assert sum(n for text, n in first.items() if "movement.seq" in text) == 2  # one of each date
    assert sum(n for text, n in second.items() if "FROM movement" in text) == 0
