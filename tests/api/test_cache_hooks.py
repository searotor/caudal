"""Writes through the HTTP routes that change every cached daily value (SPEC 5.9): the
settlement account of an account, the base currency and `stale_price_days`, and the wipe; the
daily job fills the cache. Invented data only."""

from __future__ import annotations

import asyncio
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from app.core.types import MovementType
from app.db import models as m
from tests.api.conftest import Harness
from tests.db import factories as f

JSON = {"Accept": "application/json"}


def _post(h: Harness, path: str, body: dict[str, Any]) -> Any:
    return h.call("admin", "POST", path, json_body=body, headers=JSON)


def _world(h: Harness) -> dict[str, int]:
    with h.services.factory.begin() as s:
        bank = f.institution(s, "Banco Inventado")
        c = f.account(s, bank, "C")
        other = f.account(s, bank, "Otra")
        sec = f.account(s, bank, "S", type=m.AccountType.BROKERAGE, cash_tracking=False)
        sec.settlement_account_id = c.id
        x = f.instrument(s, "X")
        f.movement(s, c, trade_date=date(2024, 1, 1), amount=Decimal("1000"))
        f.movement(s, other, trade_date=date(2024, 1, 1), amount=Decimal("1000"))
        f.movement(
            s, sec, type=MovementType.BUY, trade_date=date(2024, 1, 3),
            amount=Decimal("-100"), instrument_id=x.id, units=Decimal("10"),
            price=Decimal("10"),
        )  # fmt: skip
        return {"C": c.id, "S": sec.id, "Otra": other.id}


def _count(h: Harness, account_id: int | None = None) -> int:
    with h.services.factory() as s:
        stmt = select(func.count()).select_from(m.DailyAccountValue)
        if account_id is not None:
            stmt = stmt.where(m.DailyAccountValue.account_id == account_id)
        return int(s.scalar(stmt) or 0)


def test_the_daily_job_fills_the_cache(harness: Harness) -> None:
    _world(harness)
    assert _count(harness) == 0
    asyncio.run(harness.services.maintenance.run())  # the network is a stub
    assert _count(harness) > 0


def test_a_new_settlement_account_invalidates_from_the_beginning(harness: Harness) -> None:
    ids = _world(harness)
    harness.services.summary.refresh_daily_cache()
    assert _count(harness, ids["S"]) and _count(harness, ids["Otra"])
    r = _post(harness, f"/accounts/{ids['S']}", {"settlement_account_id": ids["Otra"]})
    assert r.status_code == 200, r.text
    # S, its old (C) and its new (Otra) settlement accounts: every row gone.
    assert _count(harness) == 0
    # A change that touches no value keeps the rows.
    harness.services.summary.refresh_daily_cache()
    n = _count(harness)
    assert _post(harness, f"/accounts/{ids['S']}", {"name": "S2"}).status_code == 200
    assert _count(harness) == n


def test_valuation_settings_clear_the_cache_and_others_do_not(harness: Harness) -> None:
    _world(harness)
    harness.services.summary.refresh_daily_cache()
    n = _count(harness)
    assert _post(harness, "/settings", {"liquidity_horizon_months": 6}).status_code == 200
    assert _count(harness) == n
    assert _post(harness, "/settings", {"stale_price_days": 9}).status_code == 200
    assert _count(harness) == 0
    harness.services.summary.refresh_daily_cache()
    assert _post(harness, "/settings", {"stale_price_days": 9}).status_code == 200  # unchanged
    assert _count(harness) == n
    assert _post(harness, "/settings", {"base_currency": "USD"}).status_code == 200
    assert _count(harness) == 0
