"""What every part of the forecast service shares: its error and the reads of the planned items."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow.errors import CashflowDomainError
from app.core.calc.model import PlannedItemInfo
from app.core.types import Actor
from app.db import models as m
from app.db.clock import local_today_factory
from app.db.repository import SqlLedgerRepository

W_PLANNED_FX_MISSING: Final = "W_PLANNED_FX_MISSING"


class ForecastError(CashflowDomainError):
    """A refused forecast request; `code` is a closed ``E_*`` code."""


def actor_text(actor: Actor) -> str:
    return f"{actor.kind}:{actor.id}" if actor.id else actor.kind


class ForecastBase:
    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        secret: bytes,
        today: Callable[[], date] | None = None,
    ) -> None:
        self._factory = factory
        self._secret = secret
        self._repo = SqlLedgerRepository(factory)
        self._today = today or local_today_factory(factory)

    def _items(self, session: Session) -> list[PlannedItemInfo]:
        return self._repo.load_planned_items(session=session)

    @staticmethod
    def _names(session: Session) -> dict[int, str]:
        rows = session.execute(select(m.PlannedItem.id, m.PlannedItem.name))
        return {i: n for i, n in rows}

    @staticmethod
    def _item(session: Session, item_id: int) -> m.PlannedItem:
        row = session.get(m.PlannedItem, item_id)
        if row is None:
            raise ForecastError("E_PLANNED_NOT_FOUND")
        return row
