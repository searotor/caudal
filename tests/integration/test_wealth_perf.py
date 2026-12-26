"""SPEC 13 row 8c, criterion 16: the large demo plus 50 loans and 200 assets. Net worth `all`
and the summary in < 1 s; then, with 20 000 more movements in a charge account, the links screen
in < 2 s. Generated data."""

from __future__ import annotations

import importlib.util
import os
import time
from collections.abc import Callable
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.api.summary import SummaryService
from app.cashflow.service import CashflowService
from app.core.types import SYSTEM_ACTOR, MovementType
from app.db import models as m
from app.wealth.links import LoanLinksService
from app.wealth.networth import NetWorthService
from tests.integration.test_demo_imports import (  # noqa: F401 - fixtures of the module
    TODAY,
    World,
    demo_out,
    run_import,
    world,
)

pytestmark = pytest.mark.slow
_fixtures = (demo_out, date)
_SPEC = importlib.util.spec_from_file_location(
    "demo_wealth", Path(__file__).resolve().parents[2] / "demo" / "wealth.py"
)
assert _SPEC is not None
assert _SPEC.loader is not None
demo = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(demo)


def _populate(world: World) -> int:  # noqa: F811
    with world.factory.begin() as session:
        institution = m.Institution(name="Invented lender")
        session.add(institution)
        session.flush()
        charge = m.Account(
            institution_id=institution.id,
            name="Invented charges",
            currency="EUR",
            type=m.AccountType.CURRENT,
            cash_tracking=True,
            counts_as_liquidity=True,
        )
        session.add(charge)
        session.flush()
        series = m.ValueSeries(
            source=m.IndexSource.MANUAL,
            code="perf",
            name="Invented index",
            frequency=m.IndexFrequency.MONTHLY,
            confirmed_by="system:",
        )
        session.add(series)
        session.flush()
        session.add_all(
            m.ValueIndex(series_id=series.id, on_date=on, value=value, origin=m.IndexOrigin.MANUAL)
            for on, value in demo.index_points()
        )
        assets = [
            m.Asset(
                **row,
                asset_class=m.AssetClass.REAL_ESTATE,
                subtype=m.AssetSubtype.HOME,
                currency="EUR",
                model=m.ValuationModelKind.INDEX,
                series_id=series.id,
            )
            for row in demo.assets()
        ]
        session.add_all(assets)
        session.flush()
        for row, asset in zip(demo.loans(), assets, strict=False):
            loan = m.Loan(
                **row,
                purpose=m.LoanPurpose.MORTGAGE,
                currency="EUR",
                frequency=m.LoanFrequency.MONTHLY,
                system=m.LoanSystem.FRENCH,
                day_count=m.LoanDayCount.D30_360,
                rate_type=m.LoanRateType.FIXED,
                charge_account_id=charge.id,
                include_in_forecast=True,
            )
            session.add(loan)
            session.flush()
            session.add(m.LoanAsset(loan_id=loan.id, asset_id=asset.id))
        return charge.id


def _add_charges(world: World, account_id: int) -> None:  # noqa: F811
    with world.factory.begin() as session:
        start = TODAY - timedelta(days=700)
        session.add_all(
            m.Movement(
                account_id=account_id,
                type=MovementType.WITHDRAWAL,
                trade_date=start + timedelta(days=n % 700),
                seq=n,
                amount=Decimal(-(400 + n % 300)),
                currency="EUR",
                origin=m.MovementOrigin.MANUAL,
            )
            for n in range(20_000)
        )


def _timed(action: Callable[[], Any]) -> float:
    best = float("inf")
    for _ in range(3):
        start = time.perf_counter()
        action()
        best = min(best, time.perf_counter() - start)
    return best


def test_net_worth_summary_and_links_on_the_large_demo(world: World) -> None:  # noqa: F811
    from tests.integration.test_demo_imports import FILES

    for name, profile, target, real in FILES:
        run_import(world, name, profile, target, real=real)
    run_import(
        world, "fondos_gestora_operaciones_grande.csv", "fondos_gestora_csv.yaml", 4, real=False
    )
    charge = _populate(world)
    factory = world.factory
    cashflow = CashflowService(factory, today=lambda: TODAY)
    summary = SummaryService(factory, cashflow, today=lambda: TODAY)
    networth = NetWorthService(factory, summary.engine, today=lambda: TODAY)
    links = LoanLinksService(factory, today=lambda: TODAY)
    summary.summary(SYSTEM_ACTOR)  # fills the caches
    slack = float(os.environ.get("CAUDAL_PERF_SLACK", "1"))

    def recompute() -> None:
        summary.invalidate()
        summary.summary(SYSTEM_ACTOR)

    took = {
        "summary": _timed(recompute),
        "series": _timed(lambda: networth.series(SYSTEM_ACTOR, "all")),
    }
    assert took["summary"] < 1.0 * slack, took
    assert took["series"] < 1.0 * slack, took
    _add_charges(world, charge)
    since = TODAY - timedelta(days=365)
    took["links"] = _timed(lambda: links.links(SYSTEM_ACTOR, since, TODAY, "proposals", 1))
    assert took["links"] < 2.0 * slack, took
