"""SPEC 13 row 8c, criterion 6: creating assets and loans changes no figure of TWR, XIRR,
`daily_account_value`, `daily_flow` or the financial net worth (comparison before and after).

The invented demo is imported, the caches are filled and every figure is read; then assets (three
valuation models, one with a valuation) and loans (French and German, one linked to two assets,
with holders and a charge account) are created through the services and everything is read again.
Assets and loans live outside the engine (SPEC 5.13, decision «opción (b)»): the figures must be
identical, digit by digit.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select

from app.api.summary import SummaryService
from app.cashflow.service import CashflowService
from app.core.types import SYSTEM_ACTOR, Scope, ScopeKind
from app.db import models as m
from app.db.value_cache import DailyValueCache
from app.wealth.assets import AssetInput, AssetsService, ValuationInput
from app.wealth.loans import HolderShareIn, LoanInput, LoansService
from app.wealth.networth import NetWorthService
from tests.integration.test_demo_imports import (  # noqa: F401 - fixtures of the module
    FILES,
    TODAY,
    World,
    demo_out,
    run_import,
    world,
)

pytestmark = pytest.mark.slow
_fixtures = (demo_out,)
HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)
PERIODS = [
    (date(2024, 1, 1), TODAY),
    (date(2025, 1, 1), date(2025, 12, 31)),
    (TODAY - timedelta(days=90), TODAY),
]


def _figures(world: World) -> dict[str, Any]:  # noqa: F811
    """Every figure the criterion names, read from the services, the engine and the cache."""
    factory = world.factory
    DailyValueCache(factory).refresh(TODAY)
    cashflow = CashflowService(factory, today=lambda: TODAY)
    summary = SummaryService(factory, cashflow, today=lambda: TODAY)
    engine = summary.engine(SYSTEM_ACTOR)
    calc = engine.calc
    with factory() as session:
        values = [
            tuple(r)
            for r in session.execute(
                select(
                    m.DailyAccountValue.account_id,
                    m.DailyAccountValue.on_date,
                    m.DailyAccountValue.value_base,
                    m.DailyAccountValue.cost_base,
                    m.DailyAccountValue.flags,
                ).order_by(m.DailyAccountValue.account_id, m.DailyAccountValue.on_date)
            )
        ]
        flows = sorted(
            tuple(getattr(r, c.key) for c in m.DailyFlow.__table__.columns)
            for r in session.scalars(select(m.DailyFlow))
        )
        account_ids = sorted(session.scalars(select(m.Account.id)))
        holder_ids = sorted(session.scalars(select(m.Holder.id)))
    scopes = [
        HOUSEHOLD,
        *(Scope(ScopeKind.ACCOUNT, a) for a in account_ids),
        *(Scope(ScopeKind.HOLDER, h) for h in holder_ids),
    ]
    performance = {}
    for scope in scopes:
        for start, end in PERIODS:
            s = calc.summary(scope, start, end)
            performance[scope, start, end] = (
                s.twr,
                s.twr_annualized,
                s.xirr,
                s.value_start,
                s.value_end,
                s.net_flows,
            )
    networth = NetWorthService(factory, summary.engine, today=lambda: TODAY)
    return {
        "daily_account_value": values,
        "daily_flow": flows,
        "performance": performance,
        "financial": calc.value(HOUSEHOLD, TODAY),
        "financial_shown": networth.today(SYSTEM_ACTOR)["financial"],
        "financial_by_holder": [
            networth.today(SYSTEM_ACTOR, holder_id=h)["financial"] for h in holder_ids
        ],
    }


def _add_holders(world: World) -> None:  # noqa: F811
    """Two invented holders sharing every account 60/40 (set up before the first reading)."""
    with world.factory.begin() as session:
        first = m.Holder(display_name="Holder one", sensor_slug="holder_one")
        second = m.Holder(display_name="Holder two", sensor_slug="holder_two")
        session.add_all([first, second])
        session.flush()
        for account_id in session.scalars(select(m.Account.id)):
            session.add(
                m.AccountHolder(account_id=account_id, holder_id=first.id, share_pct=Decimal(60))
            )
            session.add(
                m.AccountHolder(account_id=account_id, holder_id=second.id, share_pct=Decimal(40))
            )


def _create_assets_and_loans(world: World) -> None:  # noqa: F811
    factory = world.factory
    with factory() as session:
        holders = sorted(session.scalars(select(m.Holder.id)))
        charge = session.scalars(
            select(m.Account.id)
            .where(m.Account.type == m.AccountType.CURRENT)
            .order_by(m.Account.id)
        ).first()
    assert holders
    assert charge is not None
    assets = AssetsService(factory, today=lambda: TODAY)
    loans = LoansService(factory, today=lambda: TODAY)
    home = assets.create(
        AssetInput(
            name="Invented flat",
            asset_class="real_estate",
            subtype="home",
            currency="EUR",
            acquired_on=date(2019, 6, 3),
            acquisition_price=Decimal("180000.00"),
            model="fixed_rate",
            annual_rate_pct=Decimal("2.5"),
            holders=[HolderShareIn(holder_id=holders[0], share_pct=Decimal(100))],
        ),
        SYSTEM_ACTOR,
    )
    garage = assets.create(
        AssetInput(
            name="Invented garage",
            asset_class="real_estate",
            subtype="garage",
            currency="EUR",
            acquired_on=date(2021, 2, 1),
            acquisition_price=Decimal("20000.00"),
            model="none",
        ),
        SYSTEM_ACTOR,
    )
    assets.set_valuation(
        garage,
        ValuationInput(on_date=date(2025, 6, 30), value=Decimal("21500.00"), origin="appraisal"),
        SYSTEM_ACTOR,
    )
    assets.create(
        AssetInput(
            name="Invented car",
            asset_class="vehicle",
            subtype="car",
            currency="EUR",
            acquired_on=date(2023, 3, 1),
            acquisition_price=Decimal("24000.00"),
            model="fixed_rate",
            annual_rate_pct=Decimal("-12"),
        ),
        SYSTEM_ACTOR,
    )
    mortgage = loans.create(
        LoanInput(
            name="Invented mortgage",
            purpose="mortgage",
            currency="EUR",
            principal=Decimal("150000.00"),
            signed_on=date(2019, 6, 3),
            first_payment_on=date(2019, 7, 3),
            n_payments=300,
            frequency="monthly",
            system="french",
            rate_type="fixed",
            initial_rate_pct=Decimal("2.1"),
            charge_account_id=charge,
            holders=[HolderShareIn(holder_id=holders[0], share_pct=Decimal(100))],
        ),
        SYSTEM_ACTOR,
    )
    loans.set_assets(mortgage, [(home, None), (garage, None)], SYSTEM_ACTOR)
    loans.create(
        LoanInput(
            name="Invented car loan",
            purpose="vehicle",
            currency="EUR",
            principal=Decimal("15000.00"),
            signed_on=date(2023, 3, 1),
            first_payment_on=date(2023, 4, 1),
            n_payments=60,
            frequency="monthly",
            system="german",
            rate_type="fixed",
            initial_rate_pct=Decimal("5.5"),
        ),
        SYSTEM_ACTOR,
    )


def test_assets_and_loans_change_no_existing_figure(world: World) -> None:  # noqa: F811
    for name, profile, target, real in FILES:
        run_import(world, name, profile, target, real=real)
    _add_holders(world)
    before = _figures(world)
    assert before["daily_account_value"]
    assert before["daily_flow"]
    _create_assets_and_loans(world)
    after = _figures(world)
    for key in before:
        assert after[key] == before[key], key
    # The financial figure shown next to the net worth is V_household (5.13.6), and the net worth
    # now differs from it by the assets and debts.
    networth = NetWorthService(
        world.factory,
        SummaryService(
            world.factory, CashflowService(world.factory, today=lambda: TODAY), today=lambda: TODAY
        ).engine,
        today=lambda: TODAY,
    ).today(SYSTEM_ACTOR)
    assert networth["net"] != networth["financial"]
    assert networth["financial"] == before["financial_shown"]
