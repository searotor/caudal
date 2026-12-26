"""What is kept or shared to answer the pages faster gives the same figures, and is dropped by
the next write (1.0.0rc3). Invented data."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.api.summary import SummaryService
from app.cashflow.service import CashflowService
from app.core.calc.cashflow import add_months
from app.core.types import SYSTEM_ACTOR, Scope, ScopeKind
from app.db import models as m
from app.db.generation_cache import GenerationCache
from app.db.repository import SqlLedgerRepository
from app.forecast.service import ForecastService
from app.imports.matches import MatchService
from app.imports.reconciliation import (
    Reconciler,
    load_declared,
    reconciliation_tolerances,
    run_reconcile,
)
from app.wealth.bank_check import BankCheck
from tests.imports.recon_support import (
    MT,
    add,
    extend_seed,
    snapshot,
    truthful_ledger,
    truthful_snapshots,
)
from tests.imports.service_support import ADMIN, Env

D = Decimal
TODAY = date(2024, 3, 15)


@pytest.fixture
def ids(env: Env) -> dict[str, int]:
    found = extend_seed(env)
    truthful_ledger(env, found)
    return found


def test_generation_cache_keeps_until_a_write_and_never_an_error(env: Env) -> None:
    cache: GenerationCache[str, int] = GenerationCache(2)
    built: list[str] = []

    def build(key: str) -> int:
        built.append(key)
        return len(built)

    assert [cache.get("a", lambda: build("a")) for _ in range(3)] == [1, 1, 1]
    with pytest.raises(ZeroDivisionError):
        cache.get("e", lambda: 1 // 0)
    assert cache.get("e", lambda: build("e")) == 2
    cache.get("c", lambda: build("c"))  # the oldest goes
    assert cache.get("a", lambda: build("a")) == 4
    with env.factory.begin() as session:  # any write transaction
        session.add(m.Setting(key="bank_check_months", value="3"))
    assert cache.get("a", lambda: build("a")) == 5


def test_overview_with_shared_ledgers_is_the_same_and_sees_a_write(
    env: Env, ids: dict[str, int]
) -> None:
    snaps = truthful_snapshots(env, ids)
    # an earlier date and a declared instrument nothing moved: a ledger of its own
    snapshot(env, ids["funds2"], [{"instrument": ids["fc"], "units": D("1")}], as_of=TODAY)
    reconciler = Reconciler(env.factory)
    first = reconciler.overview()
    assert [x.status for x in first].count("diff") == 1
    with env.factory() as session:
        for status in first:
            declared, _ = load_declared(session, status.snapshot_id)
            alone = run_reconcile(
                reconciler._load_ledger(session, declared),
                declared,
                reconciliation_tolerances(session),
            )
            assert status.diff_lines == sum(1 for x in alone.lines if x.status != "ok")
            assert reconciler.report(status.snapshot_id) == alone
    assert reconciler.overview() == first
    first.clear()  # the caller's list is its own
    assert reconciler.overview([ids["cash"]])[0].status == "ok"
    add(env, account=ids["cash"], type=MT.CONTRIBUTION, day=date(2024, 2, 2), amount=D("5"))
    assert reconciler.overview([ids["cash"]])[0].status == "diff"
    assert not reconciler.report(snaps["cash"]).ok


def test_the_check_page_sees_a_write(env: Env, ids: dict[str, int]) -> None:
    reconciler = Reconciler(env.factory)
    matches = MatchService(env.factory)
    check = BankCheck(env.factory, reconciler, matches, today=lambda: TODAY)
    before = check.form(ids["funds"], ADMIN)
    assert check.review(ids["funds"], ADMIN) == check.review(ids["funds"], ADMIN)
    assert check.form(ids["funds"], ADMIN) == before
    add(env, account=ids["funds"], instrument=ids["fa"], type=MT.BUY, day=date(2024, 3, 2),
        units=D("1"), amount=D("-6"))  # fmt: skip
    after = check.form(ids["funds"], ADMIN)
    assert after["positions"][0]["units"] == before["positions"][0]["units"] + D("1")


@pytest.mark.parametrize("loaded", [False, True])
def test_trend_is_the_month_and_the_series(env: Env, ids: dict[str, int], loaded: bool) -> None:
    service = CashflowService(env.factory, today=lambda: TODAY)
    month = date(2024, 3, 1)
    ledger = SqlLedgerRepository(env.factory).load(TODAY) if loaded else None
    report, series = service.trend(SYSTEM_ACTOR, month, months=6, ledger=ledger)
    assert report == service.month(month, SYSTEM_ACTOR)
    assert series == service.series(SYSTEM_ACTOR, end_month=month, months=6)
    assert [x.month for x in series] == [add_months(month, -k) for k in range(5, -1, -1)]
    assert any(x.savings for x in series)


def test_periods_of_an_engine_are_those_of_its_calculator(env: Env, ids: dict[str, int]) -> None:
    cashflow = CashflowService(env.factory, today=lambda: TODAY)
    service = SummaryService(env.factory, cashflow, today=lambda: TODAY)
    engine = service.engine(SYSTEM_ACTOR)
    scope = Scope(ScopeKind.ACCOUNT, ids["funds"])
    for start in (date(2024, 1, 1), date(2024, 3, 1)):
        expected = engine.calc.summary(scope, start, TODAY)
        assert engine.period(scope, start, TODAY) == expected
        assert engine.period(scope, start, TODAY) is engine.period(scope, start, TODAY)
    add(env, account=ids["cash"], type=MT.CONTRIBUTION, day=date(2024, 2, 2), amount=D("5"))
    assert service.engine(SYSTEM_ACTOR) is not engine


def test_scenarios_are_kept_until_a_write(env: Env, ids: dict[str, int]) -> None:
    service = ForecastService(env.factory, secret=b"k" * 32, today=lambda: TODAY)
    first = service.scenarios(SYSTEM_ACTOR)
    assert service.scenarios(SYSTEM_ACTOR) == first
    add(env, account=ids["cash"], type=MT.CONTRIBUTION, day=date(2024, 2, 2), amount=D("5"))
    after = service.scenarios(SYSTEM_ACTOR)
    assert D(after["liquidity"]) == D(first["liquidity"]) + D("5")
