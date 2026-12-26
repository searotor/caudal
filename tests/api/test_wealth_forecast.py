"""The hand calculated example of SPEC 5.8.5 through the forecast, the summary and the MQTT
snapshot: loan installments are planned expenses, a deposit maturity is own money."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from app.api.summary import SummaryService
from app.cashflow.service import CashflowService
from app.core.types import SYSTEM_ACTOR, MovementType
from app.db import models as m
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.forecast.service import ForecastService
from app.mqtt.snapshot import build_snapshot

TODAY = date(2025, 4, 1)


def test_example_of_5_8_5(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "f.db")
    upgrade_to_head(engine)
    factory = make_session_factory(engine)
    with factory.begin() as session:
        session.add(m.Institution(id=1, name="Invented"))
        session.flush()
        session.add(m.Account(id=1, institution_id=1, name="Cash", currency="EUR",
                              type=m.AccountType.CURRENT, cash_tracking=True,
                              counts_as_liquidity=True))  # fmt: skip
        session.add(m.Account(id=2, institution_id=1, name="Deposit", currency="EUR",
                              type=m.AccountType.TERM_DEPOSIT, cash_tracking=True,
                              counts_as_liquidity=False, maturity_on=date(2025, 5, 15)))  # fmt: skip
        session.flush()
        for n, (account, amount) in enumerate(((1, "10000"), (2, "5000")), start=1):
            session.add(
                m.Movement(
                    account_id=account,
                    type=MovementType.CONTRIBUTION,
                    trade_date=date(2025, 1, 10),
                    amount=Decimal(amount),
                    currency="EUR",
                    seq=n,
                    origin=m.MovementOrigin.MANUAL,
                )
            )
        # 100 000 at 3 % over 240 months from 2025-02-10: installments of 554.60
        session.add(
            m.Loan(
                id=1,
                name="Invented loan",
                purpose=m.LoanPurpose.MORTGAGE,
                currency="EUR",
                principal=Decimal(100000),
                signed_on=date(2025, 1, 10),
                first_payment_on=date(2025, 2, 10),
                n_payments=240,
                frequency=m.LoanFrequency.MONTHLY,
                system=m.LoanSystem.FRENCH,
                day_count=m.LoanDayCount.D30_360,
                rate_type=m.LoanRateType.FIXED,
                initial_rate_pct=Decimal(3),
                include_in_forecast=True,
            )
        )
    with factory.begin() as session:
        session.merge(m.Setting(key="liquidity_horizon_months", value="3"))

    forecast = ForecastService(factory, secret=b"k" * 32, today=lambda: TODAY)
    data = forecast.scenarios(SYSTEM_ACTOR)
    assert data["liquidity"] == "15000.00"
    assert data["planned_expenses_horizon"] == "1663.80"
    assert data["coverage"] == "13336.20"
    assert [p["conservative"] for p in data["points"]] == ["9445.40", "13890.80", "13336.20"]
    assert [p["planned"] for p in data["points"]] == ["9445.40", "13890.80", "13336.20"]
    calendar = forecast.calendar(SYSTEM_ACTOR)
    assert calendar["totals"] == {"income": "0.00", "expense": "1109.20", "deposits": "5000.00"}

    cashflow = CashflowService(factory, today=lambda: TODAY)
    summary = SummaryService(factory, cashflow, today=lambda: TODAY, use_daily_cache=False).summary(
        SYSTEM_ACTOR
    )
    assert summary["planned_expenses_horizon"] == Decimal("1663.80")
    assert summary["coverage"] == Decimal("13336.20")

    snapshot = build_snapshot(factory, today=lambda: TODAY)
    assert snapshot.planned_expenses_horizon == Decimal("1663.80")
    assert snapshot.liquidity == Decimal(15000)
    assert snapshot.loans_outstanding > Decimal(99000)
    assert snapshot.net_worth_total == snapshot.net_worth - snapshot.loans_outstanding
    assert snapshot.days_to_rate_review is None
    engine.dispose()


def test_a_deposit_after_the_projected_months_stays_in_the_cash(tmp_path: Path) -> None:
    """H = 3 from 2025-04-01 projects April to June; a deposit of 2025-07-01 is inside the
    liquidity window but after the last month, so the scenarios keep it in their start."""
    engine = create_db_engine(tmp_path / "d.db")
    upgrade_to_head(engine)
    factory = make_session_factory(engine)
    with factory.begin() as session:
        session.add(m.Institution(id=1, name="Invented"))
        session.flush()
        session.add(m.Account(id=2, institution_id=1, name="Deposit", currency="EUR",
                              type=m.AccountType.TERM_DEPOSIT, cash_tracking=True,
                              counts_as_liquidity=False, maturity_on=date(2025, 7, 1)))  # fmt: skip
        session.flush()
        session.add(
            m.Movement(
                account_id=2,
                type=MovementType.CONTRIBUTION,
                trade_date=date(2025, 1, 10),
                amount=Decimal(5000),
                currency="EUR",
                seq=1,
                origin=m.MovementOrigin.MANUAL,
            )
        )
        session.merge(m.Setting(key="liquidity_horizon_months", value="3"))
    data = ForecastService(factory, secret=b"k" * 32, today=lambda: TODAY).scenarios(SYSTEM_ACTOR)
    assert data["liquidity"] == "5000.00"
    assert [p["conservative"] for p in data["points"]] == ["5000.00"] * 3
    engine.dispose()
