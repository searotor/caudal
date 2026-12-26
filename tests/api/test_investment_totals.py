"""Totals of the investments in the Portfolio and on the Summary, and the interest earned on the
Summary (0.1.0.dev14). Invented data only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from sqlalchemy import select

from app.auth.modes import Mode
from app.core.calc.model import Holding
from app.core.calc.totals import investment_totals
from app.db import models as m
from app.db.models import MovementOrigin
from app.db.models import MovementType as T
from tests.api.conftest import build_harness

HTML = {"Accept": "text/html"}


def holding(
    cost: str | None, value: str, unrealized: str | None, instrument: int | None = 1
) -> Holding:
    return Holding(1, instrument, Decimal(1), None, None, Decimal(value),
                   None if cost is None else Decimal(cost),
                   None if unrealized is None else Decimal(unrealized), 0)  # fmt: skip


def test_the_totals_use_the_cost_of_what_is_held() -> None:
    t = investment_totals([holding("1000", "1200", "200"), holding("500", "400", "-100", 2),
                           holding(None, "50", None, 3), holding(None, "999", None, None)])  # fmt: skip
    assert (t.cost, t.value, t.unrealized) == (Decimal(1500), Decimal(1650), Decimal(100))
    assert t.unrealized_pct is not None
    assert round(t.unrealized_pct, 4) == Decimal("0.0667")
    assert (t.complete, t.positions) == (False, 3)
    assert investment_totals([]).unrealized_pct is None


def test_portfolio_and_summary_show_the_same_totals(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "data", Mode.STANDALONE)
    today = datetime.now(UTC).date()
    with h.services.factory.begin() as s:
        bank = m.Institution(name="Invented Bank")
        s.add(bank)
        s.flush()
        funds = m.Account(institution_id=bank.id, name="Invented funds",
                          type=m.AccountType.FUND_ACCOUNT, currency="EUR", cash_tracking=False,
                          counts_as_liquidity=False)  # fmt: skip
        savings = m.Account(institution_id=bank.id, name="Invented savings",
                            type=m.AccountType.SAVINGS, currency="EUR", cash_tracking=True,
                            counts_as_liquidity=True)  # fmt: skip
        fund = m.Instrument(other_code="QZ-T", name="Invented fund", kind="fund",
                            asset_class="equity", currency="EUR")  # fmt: skip
        s.add_all([funds, savings, fund])
        s.flush()
        s.add(m.Movement(account_id=funds.id, instrument_id=fund.id, type=T.BUY,
                         trade_date=today - timedelta(days=40), units=Decimal(10),
                         amount=Decimal("-1000"), currency="EUR", origin=MovementOrigin.MANUAL))  # fmt: skip
        s.add(m.Price(instrument_id=fund.id, on_date=today - timedelta(days=1),
                      price=Decimal(120), currency="EUR", source="manual"))  # fmt: skip
        interest = s.scalar(select(m.Category.id).where(m.Category.system_key == "income.interest"))
        s.add(m.Movement(account_id=savings.id, type=T.CONTRIBUTION, trade_date=today,
                         amount=Decimal("12.34"), currency="EUR", origin=MovementOrigin.MANUAL,
                         category_id=interest, category_source="manual",
                         description="Invented interest"))  # fmt: skip
    portfolio = h.call("admin", "GET", "/instruments", headers=HTML).text
    home = h.call("admin", "GET", "/", headers=HTML).text
    for page in (portfolio, home):
        assert "1.000,00" in page and "1.200,00" in page and "+200,00" in page
        assert "+20,00" in page
    assert 'id="interest-earned"' in home and "12,34" in home
    guest = h.call("guest", "GET", "/", headers=HTML).text
    assert "1.200,00" not in guest and "12,34" not in guest
    h.services.engine.dispose()
