"""The rows of a query, newest first, handed out window by window.

A scan of many years works in pieces. With one of these it asks the database once, whatever the
number of pieces, and still holds in memory only the rows of a piece and its margins.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Final

from sqlalchemy import Select
from sqlalchemy.orm import Session

from app.db import models as m

_FETCH: Final = 1000


class NewestFirst:
    """``query`` selects columns of ``movement``, ``id`` and ``trade_date`` among them."""

    def __init__(self, session: Session, query: Select[*tuple[Any, ...]]) -> None:
        self._result = session.execute(
            query.order_by(None).order_by(m.Movement.trade_date.desc(), m.Movement.id),
            execution_options={"yield_per": _FETCH},
        )
        self._held: list[Any] = []
        self._next: Any = self._result.fetchone()

    def window(self, start: date, end: date, limit: int) -> tuple[list[Any], bool]:
        """The rows of ``[start, end]`` by id, and whether there are ``limit`` or more: then they
        are not all there and no other window may be asked for. Each window starts and ends
        before the last one; they may overlap."""
        self._held = [r for r in self._held if r.trade_date <= end]
        if len(self._held) >= limit:  # the limit may be lower than that of the last window
            return [], True
        while self._next is not None and self._next.trade_date >= start:
            if self._next.trade_date <= end:
                self._held.append(self._next)
                if len(self._held) >= limit:
                    return [], True
            self._next = self._result.fetchone()
        return sorted(self._held, key=lambda r: r.id), False

    def close(self) -> None:
        self._result.close()
