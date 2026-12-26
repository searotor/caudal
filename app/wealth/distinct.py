"""The planned items that the user said are not the payment of a loan («They are different»)."""

from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import models as m

# Setting: the [loan id, planned item id] pairs that the user said are different expenses.
DISTINCT_KEY = "loan_planned_distinct"
_MAX_DISTINCT = 1000


def distinct_pairs(session: Session) -> set[tuple[int, int]]:
    raw = session.scalar(select(m.Setting.value).where(m.Setting.key == DISTINCT_KEY))
    if raw is None:
        return set()
    return {(int(loan), int(item)) for loan, item in json.loads(raw)}


def set_distinct(session: Session, loan_id: int, item_id: int, distinct: bool) -> None:
    """Remember, or forget, that the item is not the payment of the loan. The pairs of a loan or
    an item that no longer exist are dropped."""
    pairs = distinct_pairs(session)
    (pairs.add if distinct else pairs.discard)((loan_id, item_id))
    _store(session, pairs)


def _store(session: Session, pairs: set[tuple[int, int]]) -> None:
    loans, items = (
        set(session.scalars(select(m.Loan.id))),
        set(session.scalars(select(m.PlannedItem.id))),
    )
    kept = sorted(p for p in pairs if p[0] in loans and p[1] in items)[:_MAX_DISTINCT]
    text = json.dumps([list(p) for p in kept], separators=(",", ":"))
    row = session.get(m.Setting, DISTINCT_KEY)
    if row is None:
        session.add(m.Setting(key=DISTINCT_KEY, value=text))
    else:
        row.value = text


def forget_distinct(session: Session) -> None:
    """After deleting a loan or a planned item, in the same transaction: SQLite may give its id
    to the next one, which must not inherit the answer."""
    session.flush()
    if distinct_pairs(session):
        _store(session, distinct_pairs(session))
