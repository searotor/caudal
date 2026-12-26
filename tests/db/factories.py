"""Invented fixtures for the persistence tests (no real data)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.types import MovementType
from app.db import models as m

D = Decimal


def institution(s: Session, name: str = "Test Bank") -> m.Institution:
    obj = m.Institution(name=name)
    s.add(obj)
    s.flush()
    return obj


def account(s: Session, inst: m.Institution, name: str = "Main", **kw: Any) -> m.Account:
    values: dict[str, Any] = {
        "institution_id": inst.id,
        "name": name,
        "type": m.AccountType.CURRENT,
        "currency": "EUR",
        "cash_tracking": True,
        "counts_as_liquidity": True,
    }
    values.update(kw)
    obj = m.Account(**values)
    s.add(obj)
    s.flush()
    return obj


def instrument(s: Session, name: str = "Qz Fund", **kw: Any) -> m.Instrument:
    values: dict[str, Any] = {
        "isin": "QZ0000000001",
        "name": name,
        "kind": "fund",
        "asset_class": "equity",
        "currency": "EUR",
    }
    values.update(kw)
    obj = m.Instrument(**values)
    s.add(obj)
    s.flush()
    return obj


def movement(s: Session, acc: m.Account, **kw: Any) -> m.Movement:
    values: dict[str, Any] = {
        "account_id": acc.id,
        "type": MovementType.CONTRIBUTION,
        "trade_date": date(2024, 1, 2),
        "amount": D("100"),
        "currency": "EUR",
        "origin": m.MovementOrigin.MANUAL,
    }
    values.update(kw)
    obj = m.Movement(**values)
    s.add(obj)
    s.flush()
    return obj
