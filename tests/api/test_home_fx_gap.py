"""The Summary opens when an exchange rate of the year is missing (0.1.0.dev14). Invented."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from app.auth.modes import Mode
from app.db import models as m
from app.db.models import MovementOrigin
from app.db.models import MovementType as T
from tests.api.conftest import build_harness


def test_the_summary_opens_without_an_exchange_rate(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "data", Mode.STANDALONE)
    today = datetime.now(UTC).date()
    with h.services.factory.begin() as s:
        bank = m.Institution(name="Invented Bank")
        s.add(bank)
        s.flush()
        account = m.Account(institution_id=bank.id, name="Invented usd",
                            type=m.AccountType.SAVINGS, currency="USD", cash_tracking=True,
                            counts_as_liquidity=True)  # fmt: skip
        s.add(account)
        s.flush()
        s.add(m.Movement(account_id=account.id, type=T.CONTRIBUTION,
                         trade_date=today - timedelta(days=3), amount=Decimal(100),
                         currency="USD", origin=MovementOrigin.MANUAL))  # fmt: skip
    answer = h.call("admin", "GET", "/", headers={"Accept": "text/html"})
    assert answer.status_code == 200
    h.services.engine.dispose()
