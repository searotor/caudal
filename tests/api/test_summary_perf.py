"""Criterion 7 on the volume demo: the summary is computed in < 1 s (p95), for real.

The world is the whole demo plus the ``--large`` file (10 000 rows) imported through the real
pipeline. "Warm" (SPEC 12) means ``daily_account_value`` is filled (SPEC 5.9: the first
computation fills it) and the OS caches are hot. The summary result cache is invalidated before
every request, so each time is the real computation (ledger, FIFO, valuation of the day, TWR and
XIRR from the cached daily values, savings) and not a dictionary lookup. ``CAUDAL_PERF_SLACK``
widens the budget on shared CI runners. The cached result is also checked against the
computation without the cache.
"""

from __future__ import annotations

import os
import statistics
import time
from datetime import date

import pytest
from sqlalchemy import func, select

from app.api.summary import SummaryService
from app.cashflow.service import CashflowService
from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from tests.db.test_value_cache import _assert_same_summary
from tests.integration.test_demo_imports import (  # noqa: F401 - fixtures of the module
    TODAY,
    World,
    demo_out,
    run_import,
    world,
)

pytestmark = pytest.mark.slow
_fixtures = (demo_out, date)


def test_summary_computes_in_under_one_second_p95_on_the_large_demo(world: World) -> None:  # noqa: F811
    from tests.integration.test_demo_imports import FILES

    for name, profile, target, real in FILES:
        run_import(world, name, profile, target, real=real)
    run_import(
        world, "fondos_gestora_operaciones_grande.csv", "fondos_gestora_csv.yaml", 4, real=False
    )
    cashflow = CashflowService(world.factory, today=lambda: TODAY)
    service = SummaryService(world.factory, cashflow, today=lambda: TODAY)
    first = service.summary(SYSTEM_ACTOR)  # fills daily_account_value; imports, page cache
    with world.factory() as s:
        assert s.scalar(select(func.count()).select_from(m.DailyAccountValue))
    times: list[float] = []
    for _i in range(20):
        service.invalidate()  # the real computation, not the cached dictionary
        start = time.perf_counter()
        result = service.summary(SYSTEM_ACTOR)
        times.append(time.perf_counter() - start)
        assert result["net_worth"] is not None
    p95 = sorted(times)[18]
    slack = float(os.environ.get("CAUDAL_PERF_SLACK", "1"))
    assert p95 < 1.0 * slack, (p95, statistics.mean(times))
    uncached = SummaryService(world.factory, cashflow, today=lambda: TODAY, use_daily_cache=False)
    plain = uncached.summary(SYSTEM_ACTOR)
    _assert_same_summary(plain, first)
    _assert_same_summary(plain, result)
