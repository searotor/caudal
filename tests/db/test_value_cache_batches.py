"""F5d-B3: the cache refill holds no write lock while computing, writes in short batches, discards
what it computed if the ledger changed and bounds its work per request. Invented data only."""

from __future__ import annotations

import contextlib
import os
import threading
import time
from collections.abc import Iterator
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.db import models as m
from app.db import value_cache
from app.db.value_cache import DailyValueCache
from tests.db import factories as f

D = Decimal
TODAY = date(2024, 3, 31)
SLACK = float(os.environ.get("CAUDAL_PERF_SLACK", "1"))


def _old_accounts(factory: sessionmaker[Session], n: int, first: date) -> list[int]:
    with factory.begin() as s:
        bank = f.institution(s)
        ids = []
        for i in range(n):
            acc = f.account(s, bank, f"A{i}")
            f.movement(s, acc, trade_date=first, amount=D("100.00"))
            ids.append(acc.id)
        return ids


def _count(factory: sessionmaker[Session]) -> int:
    with factory() as s:
        return s.scalar(select(func.count()).select_from(m.DailyAccountValue)) or 0


class _TimedFactory:
    """Wraps the refill's sessionmaker and records how long each write transaction lasts."""

    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory
        self.held: list[float] = []

    def __call__(self) -> Session:
        return self._factory()

    @contextlib.contextmanager
    def begin(self) -> Iterator[Session]:
        start = time.perf_counter()
        with self._factory.begin() as session:
            yield session
        self.held.append(time.perf_counter() - start)


def test_a_writer_is_not_blocked_during_a_large_refill(factory: sessionmaker[Session]) -> None:
    """The property is about the write lock, not about wall-clock scheduling: each write
    transaction of the refill is short, and a concurrent writer always gets through well within
    `busy_timeout` (5 s). Thread scheduling under coverage on a shared CI runner adds noise to the
    writer's own latency, so that one is only bounded by `busy_timeout`."""
    _old_accounts(factory, 3, date(1900, 1, 1))  # ~45 000 rows each
    timed = _TimedFactory(factory)
    cache = DailyValueCache(timed)  # type: ignore[arg-type]
    done = threading.Event()
    worst = 0.0
    writes = 0

    def refill() -> None:
        cache.refresh(TODAY)
        done.set()

    thread = threading.Thread(target=refill)
    thread.start()
    n = 0
    while not done.is_set():
        start = time.perf_counter()
        with factory.begin() as s:  # raises "database is locked" after busy_timeout
            s.add(m.Institution(name=f"Writer {n}"))
        worst = max(worst, time.perf_counter() - start)
        writes += 1
        n += 1
        time.sleep(0.01)
    thread.join()
    assert writes > 0
    assert worst < 5.0
    assert len(timed.held) > 10  # many short transactions, not one long one
    assert max(timed.held) < 1.0 * SLACK
    assert _count(factory) > 100_000  # the refill did complete


def test_rows_computed_from_an_older_ledger_are_discarded(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _old_accounts(factory, 1, date(2024, 1, 1))
    real = value_cache.account_rows_in

    def with_a_write_in_between(calc, ranges):  # type: ignore[no-untyped-def]
        rows = real(calc, ranges)
        with factory.begin() as s:  # another request writes while we computed
            acc = s.get(m.Account, ids[0])
            assert acc is not None
            f.movement(s, acc, trade_date=date(2024, 1, 5), amount=D("50.00"))
        return rows

    monkeypatch.setattr(value_cache, "account_rows_in", with_a_write_in_between)
    ledger, _calc = DailyValueCache(factory).calculator(TODAY)
    assert _count(factory) == 0  # nothing from the stale ledger was installed
    assert len(ledger.movements) == 1  # the answer of this request is the snapshot it read
    monkeypatch.setattr(value_cache, "account_rows_in", real)
    ledger2, _calc2 = DailyValueCache(factory).calculator(TODAY)  # next request: fills, with both
    assert len(ledger2.movements) == 2
    assert _count(factory) > 0


def test_an_invalidation_during_the_computation_discards_the_rows(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.db.repository import SqlLedgerRepository

    ids = _old_accounts(factory, 1, date(2024, 1, 1))
    real = value_cache.account_rows_in

    def with_an_invalidation(calc, ranges):  # type: ignore[no-untyped-def]
        rows = real(calc, ranges)
        SqlLedgerRepository(factory).invalidate_cache(frozenset(ids), date(2024, 1, 1))
        return rows

    monkeypatch.setattr(value_cache, "account_rows_in", with_an_invalidation)
    DailyValueCache(factory).calculator(TODAY)
    assert _count(factory) == 0


def test_the_work_per_request_is_bounded_and_the_daily_job_finishes(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = _old_accounts(factory, 3, date(2024, 1, 1))  # 91 rows each
    monkeypatch.setattr(value_cache, "MAX_ROWS_PER_REQUEST", 100)
    cache = DailyValueCache(factory)
    _ledger, _calc = cache.calculator(TODAY)
    assert _count(factory) == 91  # one account this time; the request still answers
    cache.refresh(TODAY)
    with factory() as s:
        per_account = dict(
            s.execute(
                select(m.DailyAccountValue.account_id, func.count()).group_by(
                    m.DailyAccountValue.account_id
                )
            ).all()
        )
    assert per_account == dict.fromkeys(ids, 91)


def test_batches_are_short_transactions(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    _old_accounts(factory, 1, date(2024, 1, 1))
    monkeypatch.setattr(value_cache, "WRITE_BATCH", 10)
    assert DailyValueCache(factory).refresh(TODAY) == 91
    assert _count(factory) == 91
