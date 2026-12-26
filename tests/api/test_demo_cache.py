"""SPEC 5.9 on the demo: the summary and the series computed from `daily_account_value` equal
the ones computed from the ledger alone (invented demo data, seed 42)."""

from __future__ import annotations

import shutil
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.api.summary import SummaryService
from app.cashflow.service import CashflowService
from app.core.types import SYSTEM_ACTOR, Scope, ScopeKind
from app.db import models as m
from app.db.engine import create_db_engine, make_session_factory
from app.db.value_cache import DailyValueCache
from tests.db.test_value_cache import _assert_same_summary
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures

TODAY = date(2026, 1, 15)


def test_demo_summary_and_series_with_and_without_the_cache(
    baseline: Any,  # noqa: F811
    tmp_path: Path,
) -> None:
    shutil.copy(baseline.root / "caudal.db", tmp_path / "caudal.db")
    engine = create_db_engine(tmp_path / "caudal.db")
    factory = make_session_factory(engine)
    try:
        cashflow = CashflowService(factory, today=lambda: TODAY)

        def summary(cache: bool) -> dict[str, Any]:
            service = SummaryService(factory, cashflow, today=lambda: TODAY, use_daily_cache=cache)
            return service.summary(SYSTEM_ACTOR)

        plain = summary(False)
        cached = summary(True)
        with factory() as s:
            assert s.scalar(select(func.count()).select_from(m.DailyAccountValue))
        _assert_same_summary(plain, cached)
        _assert_same_summary(plain, summary(True))  # now read from the rows only

        ledger, with_rows = DailyValueCache(factory).calculator(TODAY)
        _ledger, without = DailyValueCache(factory).calculator(TODAY, use_cache=False)
        first = min(d for a in ledger.accounts if (d := without.first_activity(a)) is not None)
        tolerance = Decimal("0.00005") * len(ledger.accounts)
        scopes = [Scope(ScopeKind.HOUSEHOLD)] + [
            Scope(ScopeKind.ACCOUNT, a) for a in sorted(ledger.accounts)
        ]
        for scope in scopes:
            a = without.daily(scope, first, TODAY)
            b = with_rows.daily(scope, first, TODAY)
            for x, c in zip(a, b, strict=True):
                assert (c.on, c.inflow, c.outflow, c.flags) == (x.on, x.inflow, x.outflow, x.flags)
                assert abs(c.value - x.value) <= tolerance
                assert abs(c.cost - x.cost) <= tolerance
    finally:
        engine.dispose()
