"""SPEC 13 row 8a, criterion 15: the budgets of the new calculations, with a wide margin.

The criterion says < 1 s for the reports of a year and for `networth` over `all` (warm), and
< 2 s for the recurring detection and the links screen with 20 000 movements. The assertions
allow three times the budget (times ``CAUDAL_PERF_SLACK``) so that a loaded runner does not
fail; the measured times are printed.
"""

from __future__ import annotations

import os
import sys
import time
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import insert

from app.api.summary import SummaryService
from app.cashflow.counted import load_counted
from app.cashflow.service import CashflowService
from app.core.calc.reports import ReportCalculator, ReportFilter
from app.core.types import SYSTEM_ACTOR, MovementType
from app.db import models as m
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.forecast.service import ForecastService
from app.reports.service import ReportQuery, ReportsService, SeriesQuery
from tests.db import factories as f
from tests.integration.test_demo_imports import (  # noqa: F401 - fixtures of the module
    FILES,
    TODAY,
    World,
    demo_out,
    run_import,
    world,
)

pytestmark = pytest.mark.slow
MARGIN = 3.0 * float(os.environ.get("CAUDAL_PERF_SLACK", "1"))
SECRET = b"k" * 32
MOVEMENTS = 20_000


def _timed(label: str, budget: float, call: Callable[[], object]) -> None:
    start = time.perf_counter()
    call()
    took = time.perf_counter() - start
    sys.stdout.write(f"[criterion 15] {label}: {took:.2f} s (budget {budget:.0f} s)\n")
    assert took < budget * MARGIN, (label, took)


def test_reports_of_a_year_and_net_worth_on_the_large_demo(world: World) -> None:  # noqa: F811
    for name, profile, target, real in FILES:
        run_import(world, name, profile, target, real=real)
    run_import(
        world, "fondos_gestora_operaciones_grande.csv", "fondos_gestora_csv.yaml", 4, real=False
    )
    cashflow = CashflowService(world.factory, today=lambda: TODAY)
    summary = SummaryService(world.factory, cashflow, today=lambda: TODAY)
    reports = ReportsService(
        world.factory, secret=SECRET, today=lambda: TODAY, engine=summary.engine
    )
    year = ReportQuery(period="year", ref=str(TODAY.year - 1))
    compared = year.model_copy(update={"compare": "prev"})
    breakdown = reports.breakdown(SYSTEM_ACTOR, year)
    points = reports.networth(SYSTEM_ACTOR, "all", "kind")["points"]  # warms the cache
    sys.stdout.write(f"[criterion 15] expense {breakdown['expense']['total']}, {len(points)}\n")
    with world.factory() as s:
        counted = load_counted(s, SECRET)
    sys.stdout.write(f"[criterion 15] counted movements: {len(counted.rows)}\n")
    _timed("breakdown", 1, lambda: reports.breakdown(SYSTEM_ACTOR, year))
    _timed("compare", 1, lambda: reports.compare(SYSTEM_ACTOR, compared))
    _timed("heatmap", 1, lambda: reports.heatmap(SYSTEM_ACTOR, year, "expense"))
    _timed("counterparties", 1, lambda: reports.counterparties(SYSTEM_ACTOR, year, "expense"))
    reports.networth(SYSTEM_ACTOR, "all", "kind")  # warm the cache
    _timed("networth all", 1, lambda: reports.networth(SYSTEM_ACTOR, "all", "kind"))


def test_detection_and_links_with_twenty_thousand_movements(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "perf.db")
    upgrade_to_head(engine)
    factory = make_session_factory(engine)
    today = date(2025, 4, 10)
    first = date(2023, 4, 1)
    days = (date(2025, 3, 31) - first).days + 1
    with factory.begin() as s:
        account = f.account(s, f.institution(s), name="Cur")
        account.track_cashflow = True
        for n in range(MOVEMENTS):
            s.add(
                m.Movement(
                    account_id=account.id,
                    type=MovementType.WITHDRAWAL,
                    trade_date=first + timedelta(days=n % days),
                    seq=n,
                    amount=-Decimal(10 + n % 400),
                    currency="EUR",
                    origin=m.MovementOrigin.MANUAL,
                    counterparty=f"Invented payee {n % 900}",
                )
            )
        for n in range(15):  # 360 occurrences: below MATCH_PAIR_BUDGET
            s.add(
                m.PlannedItem(
                    direction=m.PlannedDirection.EXPENSE,
                    name=f"Item {n}",
                    amount=Decimal(10 + n),
                    currency="EUR",
                    first_due=first + timedelta(days=n % 28),
                    recurrence=m.Recurrence.MONTHLY,
                    tracked_from=first,
                    active=True,
                )
            )
    forecast = ForecastService(factory, secret=SECRET, today=lambda: today)
    _timed("recurring detection", 2, lambda: forecast.proposals(SYSTEM_ACTOR))
    seen: list[dict[str, Any]] = []
    _timed(
        "links screen",
        2,
        lambda: seen.append(forecast.links(SYSTEM_ACTOR, first, date(2025, 3, 31), "proposals", 1)),
    )
    [screen] = seen
    assert screen["warnings"] == []  # the matching was computed, not skipped
    assert screen["counts"]["proposals"] + screen["counts"]["ambiguous"] > 100
    engine.dispose()


def test_fixed_and_variable_with_a_hostile_history(tmp_path: Path) -> None:
    """THREAT_MODEL F9-M1: 100 000 movements of distinct counterparties in 500 categories, all
    of them inside the longest series. The budget is that of the calculation; reading the rows
    is timed with it through the service, with its own (wider) budget."""
    engine = create_db_engine(tmp_path / "hostile.db")
    upgrade_to_head(engine)
    factory = make_session_factory(engine)
    today = date(2025, 4, 10)
    first = date(2022, 4, 1)
    days = (date(2025, 3, 31) - first).days + 1
    with factory.begin() as s:
        account = f.account(s, f.institution(s), name="Cur")
        account.track_cashflow = True
        categories = [
            m.Category(kind=m.CategoryKindEnum.EXPENSE, name=f"Invented {n}") for n in range(500)
        ]
        s.add_all(categories)
        s.flush()
        s.execute(
            insert(m.Movement),
            [
                {
                    "account_id": account.id,
                    "type": MovementType.WITHDRAWAL,
                    "trade_date": first + timedelta(days=n % days),
                    "seq": n,
                    "amount": -Decimal(10),
                    "currency": "EUR",
                    "origin": m.MovementOrigin.MANUAL,
                    "counterparty": f"Invented payee {n}",
                    "category_id": categories[n % 500].id,
                    "category_source": m.CategorySource.MANUAL,
                }
                for n in range(100_000)
            ],
        )
    with factory() as s:
        counted = load_counted(s, SECRET)
    calc = ReportCalculator(counted.rows, counted.categories, counted.first_month)
    everything = ReportFilter(
        date(2022, 4, 1), date(2025, 3, 31), {account.id: Decimal(1)}, None, True
    )
    _timed(
        "fixed and variable, 36 months, calculation",
        1,
        lambda: calc.fixed_variable(everything, date(2025, 3, 1), 36, linked_recurring=frozenset()),
    )
    reports = ReportsService(factory, secret=SECRET, today=lambda: today)
    _timed(
        "fixed and variable, 12 months, with the load",
        3,
        lambda: reports.fixed_variable(SYSTEM_ACTOR, SeriesQuery(months=12)),
    )
    engine.dispose()
