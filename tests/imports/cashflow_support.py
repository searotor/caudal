"""Support for the category and cash-flow service tests: invented books built straight in the DB."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import MovementType
from app.db import models as m
from tests.imports.service_support import Env


def category_ids(factory: sessionmaker[Session]) -> dict[str, int]:
    """system_key -> id of the seeded categories."""
    with factory() as s:
        return {
            c.system_key: c.id
            for c in s.scalars(select(m.Category).where(m.Category.system_key.is_not(None)))
            if c.system_key is not None
        }


def add_movements(env: Env, rows: Iterable[dict[str, Any]]) -> list[int]:
    """Insert movements. Keys: account, type, day, amount, description, counterparty, plus any
    column of ``Movement`` (``category_id``...). ``seq`` is a running counter."""
    ids: list[int] = []
    with env.factory.begin() as s:
        for seq, row in enumerate(rows):
            values: dict[str, Any] = dict(row)
            account = values.pop("account")
            kind = values.pop("type", MovementType.WITHDRAWAL)
            day = values.pop("day")
            mv = m.Movement(
                account_id=account,
                type=MovementType(kind),
                trade_date=day if isinstance(day, date) else date.fromisoformat(day),
                seq=seq,
                amount=Decimal(str(values.pop("amount"))),
                currency=values.pop("currency", "EUR"),
                origin=m.MovementOrigin.MANUAL,
                **values,
            )
            s.add(mv)
            s.flush()
            ids.append(mv.id)
    return ids


def movement(env: Env, movement_id: int) -> m.Movement:
    with env.factory() as s:
        row = s.get(m.Movement, movement_id)
        assert row is not None
        s.expunge(row)
        return row


def audit_texts(env: Env) -> str:
    """Every audit row as one string (to look for sentinels)."""
    with env.factory() as s:
        rows = s.scalars(select(m.AuditLog)).all()
        return "\n".join(f"{r.action}|{r.object_type}|{r.object_id}|{r.detail}" for r in rows)
