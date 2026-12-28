"""Criterion 3.k for the month of the budget: under 1 s warm on the volume demo (the whole demo
plus the file of 10 000 rows). Warm: as in SPEC 12, with nothing written since the last visit."""

from __future__ import annotations

import os
import time

import pytest

from app.budget.estimates import BudgetEstimates
from app.budget.service import BudgetService
from app.cashflow.categories import Categories
from app.core.types import SYSTEM_ACTOR
from app.forecast.service import ForecastService
from tests.integration.test_demo_imports import (  # noqa: F401 - fixtures of the module
    FILES,
    TODAY,
    World,
    demo_out,
    run_import,
    world,
)

pytestmark = pytest.mark.slow


def test_the_month_loads_in_under_one_second_warm(world: World) -> None:  # noqa: F811
    for name, profile, target, real in FILES:
        run_import(world, name, profile, target, real=real)
    run_import(
        world, "fondos_gestora_operaciones_grande.csv", "fondos_gestora_csv.yaml", 4, real=False
    )
    secret = b"k" * 32
    estimates = BudgetEstimates(world.factory, secret=secret, today=lambda: TODAY)
    budget = BudgetService(
        world.factory, secret=secret, estimates=estimates,
        categories=Categories(world.factory), today=lambda: TODAY,
    )  # fmt: skip
    forecast = ForecastService(
        world.factory, secret=secret, today=lambda: TODAY, estimates=estimates
    )

    def load() -> None:
        month = budget.current_month()
        budget.month(SYSTEM_ACTOR, month)
        forecast.actual(SYSTEM_ACTOR, month)
        forecast.links(SYSTEM_ACTOR, month, TODAY)

    start = time.perf_counter()
    load()
    cold = time.perf_counter() - start
    times = []
    for _ in range(5):
        start = time.perf_counter()
        load()
        times.append(time.perf_counter() - start)
    assert max(times) < float(os.environ.get("CAUDAL_PERF_SLACK", "1")), (
        f"cold {cold:.3f} s, {times}"
    )
