"""Which writes empty the generation caches: data does, accounts, sessions and the audit do not
(1.0.0rc3). Invented data only."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, event

from app.auth.modes import Mode
from app.core.types import SYSTEM_ACTOR
from app.db import engine as db_engine
from app.db import models as m
from app.db.engine import (
    NON_DATA_TABLES,
    is_bookkeeping_setting,
    write_generation,
)
from app.wealth.bank_check import BankCheck
from tests.api.conftest import Harness, build_harness
from tests.api.test_checks_and_attention import book
from tests.api.test_loan_previews import post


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
        services.deposits.interest_entries(SYSTEM_ACTOR, services.secret, today.year)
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
