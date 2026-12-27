"""Which writes empty the generation caches: data does, accounts, sessions and the audit do not
(1.0.0rc3). Invented data only."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, event, func, select, update

from app.auth.modes import Mode
from app.core.calc import Calculator
from app.core.types import SYSTEM_ACTOR, Scope, ScopeKind
from app.db import engine as db_engine
from app.db import models as m
from app.db import value_cache
from app.db.engine import (
    DERIVED_ROWS,
    DERIVED_TABLES,
    NON_DATA_TABLES,
    is_bookkeeping_setting,
    write_generation,
)
from app.db.repository import SqlLedgerRepository
from app.db.value_cache import DailyValueCache
from app.wealth.bank_check import BankCheck
from tests.api.conftest import Harness, build_harness
from tests.api.test_checks_and_attention import book
from tests.api.test_loan_previews import post
from tests.imports.cashflow_support import add_movements


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield harness
    harness.services.engine.dispose()


def test_the_exempt_tables_are_these_and_exist() -> None:
    """A new table counts as data unless somebody adds it here on purpose."""
    assert set(NON_DATA_TABLES) == {
        "app_user", "user_session", "ha_user", "ha_grant", "audit_log", "provider_usage",
    }  # fmt: skip
    assert set(m.Base.metadata.tables) >= NON_DATA_TABLES
    assert not NON_DATA_TABLES & db_engine._CATEGORISATION_TABLES


def test_a_failed_sign_in_keeps_the_caches(h: Harness) -> None:
    before = write_generation()
    token = h.services.csrf.issue("anonymous")
    for name in ("nobody", "admin"):
        response = h.clients["anon"].post(
            "/login",
            json={"username": name, "password": "x" * 14},
            headers={"X-CSRF-Token": token, "Accept": "application/json"},
        )
        assert response.status_code in (401, 429)
    assert write_generation() == before


def test_a_new_home_assistant_user_keeps_the_caches(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "data", Mode.INGRESS)
    try:
        before = write_generation()
        for n in range(2):
            headers = {
                "X-Remote-User-Id": "d" * 32,
                "X-Remote-User-Name": "dora",
                "X-Remote-User-Display-Name": f"Dora{n}",
                "X-Ingress-Path": "/api/hassio_ingress/abcDEF123",
            }
            assert h.clients["anon"].get("/", headers=headers).status_code == 200
        assert write_generation() == before
    finally:
        h.services.engine.dispose()


def test_data_writes_move_the_generation_and_bookkeeping_does_not(h: Harness) -> None:
    factory = h.services.factory
    for key in ("setup_token_sha256", "credential_notices.7", "premigration_clean_start"):
        before = write_generation()
        with factory.begin() as session:
            session.add(m.Setting(key=key, value='"x"'))
        with factory.begin() as session:
            row = session.get(m.Setting, key)
            assert row is not None
            row.value = '"y"'
        with factory.begin() as session:
            session.execute(delete(m.Setting).where(m.Setting.key == key))
        assert write_generation() == before, key
    before = write_generation()
    with factory.begin() as session:
        session.add(m.Setting(key="default_country", value='"ES"'))
    assert write_generation() > before
    before = write_generation()
    with factory.begin() as session:  # one of each in the same transaction counts
        session.add(m.Setting(key="setup_token_expires_at", value='"x"'))
        session.add(m.Institution(name="Invented"))
    assert write_generation() > before


def test_what_the_cached_results_read_counts_as_data(h: Harness) -> None:
    ids = book(h)
    body = {"as_of": h.services.today().isoformat(), "cash": "10"}
    snapshot = post(h, f"/accounts/{ids['cash']}/check", body)["id"]
    services = h.services
    tables: set[str] = set()
    settings: set[str] = set()

    def record(_c: Any, _cur: Any, statement: str, parameters: Any, *_: Any) -> None:
        if not statement.lstrip().upper().startswith(("SELECT", "WITH")):
            return
        found = set(re.findall(r'\b(?:FROM|JOIN)\s+"?([a-z_]+)', statement))
        tables.update(found)
        if "setting" in found:
            settings.update(p for p in parameters if isinstance(p, str))

    for hook in services.change_hooks:
        hook()
    checker = BankCheck(
        services.factory, services.reconciler, services.matches, today=services.today
    )
    today = services.today()
    event.listen(services.engine, "before_cursor_execute", record)
    try:  # every computation that is kept in a generation cache
        services.summary.summary(SYSTEM_ACTOR)
        services.cashflow.month(today.replace(day=1), SYSTEM_ACTOR)
        services.forecast.scenarios(SYSTEM_ACTOR)
        services.deposits.interest_entries(SYSTEM_ACTOR, today.year)
        services.deposits.interest_checks(SYSTEM_ACTOR, today.year)
        services.deposits.cash_results(
            SYSTEM_ACTOR, ids["cash"], today.replace(month=1, day=1), today
        )
        services.reconciler.overview()
        checker.form(ids["broker"], SYSTEM_ACTOR)
        checker.review(ids["broker"], SYSTEM_ACTOR)
        services.reconciler.report(snapshot)
    finally:
        event.remove(services.engine, "before_cursor_execute", record)
    data = tables & set(m.Base.metadata.tables)
    assert {"movement", "account", "setting", "price"} <= data
    assert not data & NON_DATA_TABLES, data & NON_DATA_TABLES
    assert not [key for key in settings if is_bookkeeping_setting(key)]


def _stored_days(h: Harness) -> int:
    with h.services.factory() as session:
        return session.scalar(select(func.count()).select_from(m.DailyAccountValue)) or 0


def test_filling_the_daily_values_keeps_what_was_computed(h: Harness) -> None:
    """The first visit after a change is the only slow one."""
    book(h)
    services = h.services
    SqlLedgerRepository(services.factory).clear_cache()
    before = write_generation()
    engine = services.summary.engine(SYSTEM_ACTOR)
    first = services.summary.summary(SYSTEM_ACTOR)
    assert _stored_days(h) > 0  # it was filled, in that very computation
    assert write_generation() == before
    assert services.summary.engine(SYSTEM_ACTOR) is engine
    assert services.summary.summary(SYSTEM_ACTOR) is first


def test_a_refill_that_stops_half_way_is_continued_by_the_next_visit(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    ids = book(h)
    services = h.services
    old = services.today() - timedelta(days=30)
    for account in (ids["cash"], ids["broker"]):
        row = {"account": account, "day": old.isoformat(), "amount": "10"}
        add_movements(services, [{**row, "type": m.MovementType.CONTRIBUTION}])  # type: ignore[arg-type]
    SqlLedgerRepository(services.factory).clear_cache()
    monkeypatch.setattr(value_cache, "MAX_ROWS_PER_REQUEST", 1)  # one account in each visit
    days = []
    for _visit in range(4):
        services.summary.engine(SYSTEM_ACTOR)
        days.append(_stored_days(h))
    assert 0 < days[0] < days[1] == days[3]
    kept = services.summary.engine(SYSTEM_ACTOR)
    assert services.summary.engine(SYSTEM_ACTOR) is kept


def test_emptying_the_daily_values_still_counts(h: Harness) -> None:
    ids = book(h)
    services = h.services
    engine = services.summary.engine(SYSTEM_ACTOR)
    repo = SqlLedgerRepository(services.factory)
    for empty in (
        lambda: repo.invalidate_cache([ids["cash"]], services.today()),
        repo.clear_cache,
    ):
        before = write_generation()
        empty()
        assert write_generation() > before
        again = services.summary.engine(SYSTEM_ACTOR)
        assert again is not engine
        engine = again


def test_only_a_marked_write_of_the_derived_tables_is_left_out(h: Harness) -> None:
    book(h)
    factory = h.services.factory
    assert set(DERIVED_TABLES) == {"daily_account_value", "daily_flow"}
    mark = {DERIVED_ROWS: True}
    with factory.begin() as session:
        before = write_generation()
        session.execute(delete(m.DailyFlow), execution_options=mark)
        assert write_generation() == before
        session.execute(delete(m.DailyFlow))  # the mark is not inherited by the next one
        assert write_generation() > before
        before = write_generation()
        session.execute(  # nor does it cover any other table
            update(m.Account).values(name=m.Account.name), execution_options=mark
        )
        assert write_generation() > before


def test_a_movement_written_during_the_computation_is_not_missed(
    h: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refill no longer discards the result, so the write by itself has to."""
    ids = book(h)
    services = h.services
    today = services.today()
    fill = DailyValueCache._fill
    writes = []

    def fill_and_write(self: DailyValueCache, *args: Any) -> tuple[int, bool]:
        done = fill(self, *args)
        if not writes:
            writes.append(1)
            day = {"account": ids["cash"], "day": today.isoformat(), "amount": "123.45"}
            add_movements(services, [{**day, "type": m.MovementType.CONTRIBUTION}])  # type: ignore[arg-type]
            # and somebody else stores the values of the new ledger before these are read again
            SqlLedgerRepository(services.factory).invalidate_cache([ids["cash"]], today)
            DailyValueCache(services.factory).refresh(today)
        return done

    SqlLedgerRepository(services.factory).clear_cache()
    monkeypatch.setattr(DailyValueCache, "_fill", fill_and_write)
    stale = services.summary.engine(SYSTEM_ACTOR)
    assert writes
    fresh = services.summary.engine(SYSTEM_ACTOR)
    assert fresh is not stale
    assert len(fresh.ledger.movements) == len(stale.ledger.movements) + 1
    household = Scope(ScopeKind.HOUSEHOLD)
    for engine in (stale, fresh):  # its own ledger, not the values of the other one
        plain = Calculator(engine.ledger).daily(household, today, today)
        assert list(engine.calc.daily(household, today, today)) == list(plain)
