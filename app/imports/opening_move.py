"""Moving the opening balance of an account to the start of an older statement.

The commit of a batch the admin accepted (``BatchState.move_opening``) deletes the opening an
earlier import wrote and keeps what it needs to bring it back; rolling the batch back restores
it exactly (same id, amount, date and links). The saved rows live in ``import_batch.state`` of
the committed batch (``{"moved_openings": [...]}``): nothing else refers to them.

Nothing here logs; the callers audit counts only.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any, Final

from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.core.types import MovementType
from app.db import models as m
from app.imports.assemble import OpeningMove
from app.imports.types import ImportError_

STATE_KEY: Final = "moved_openings"
_SAVED: Final = (
    "id",
    "account_id",
    "trade_date",
    "value_date",
    "seq",
    "amount",
    "currency",
    "amount_base",
    "description",
    "counterparty",
    "category_id",
    "category_source",
    "category_rule_id",
    "external_id",
    "dedupe_key",
    "import_batch_id",
    "note",
    "extraordinary",
)


def detach_openings(session: Session, moves: list[OpeningMove]) -> list[dict[str, Any]]:
    """Delete the openings of ``moves`` and return what is needed to restore them.

    Raises ``E_OPENING_NOT_MOVABLE`` if one changed since the preview was assembled.
    """
    saved: list[dict[str, Any]] = []
    for move in moves:
        row = session.get(m.Movement, move.movement_id)
        if (
            row is None
            or row.account_id != move.account_id
            or row.reconciliation_kind is not None
            or row.reconciliation_snapshot_id is not None
            or row.transfer_peer_id is not None
            or session.scalar(
                select(m.Movement.id).where(m.Movement.transfer_peer_id == row.id).limit(1)
            )
            is not None
        ):
            raise ImportError_("E_OPENING_NOT_MOVABLE")
        entry: dict[str, Any] = {}
        for name in _SAVED:
            value = getattr(row, name)
            if isinstance(value, Decimal | date):
                value = format(value, "f") if isinstance(value, Decimal) else value.isoformat()
            elif hasattr(value, "value"):
                value = value.value
            entry[name] = value
        saved.append(entry)
        session.delete(row)
    session.flush()
    return saved


def state_text(saved: list[dict[str, Any]]) -> str:
    return json.dumps({STATE_KEY: saved}, separators=(",", ":")) if saved else "{}"


def saved_of(state_text_: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(state_text_) if state_text_ else {}
    except ValueError:
        return []
    raw = data.get(STATE_KEY, []) if isinstance(data, dict) else []
    return [dict(x) for x in raw if isinstance(x, dict)]


def is_held_by_another(session: Session, batch_id: int) -> bool:
    """True if another committed batch moved an opening that ``batch_id`` wrote.

    Reverting ``batch_id`` first would leave that opening restorable on top of its own: the
    other batch has to be reverted first.
    """
    rows = session.scalars(
        select(m.ImportBatch.state).where(
            m.ImportBatch.status == m.BatchStatus.COMMITTED,
            m.ImportBatch.id != batch_id,
            m.ImportBatch.state.contains(STATE_KEY),
        )
    )
    return any(e.get("import_batch_id") == batch_id for text in rows for e in saved_of(text))


def restore_openings(session: Session, saved: list[dict[str, Any]]) -> int:
    """Insert the saved openings again; returns how many. The batch that wrote an opening must
    still be committed (rolling it back removed its data: the opening does not come back).
    """
    restored = 0
    for entry in saved:
        batch = session.get(m.ImportBatch, entry["import_batch_id"])
        if batch is None or batch.status is not m.BatchStatus.COMMITTED:
            continue
        taken = session.scalar(
            select(m.Movement.id)
            .where(
                (m.Movement.id == entry["id"])
                | (
                    (m.Movement.account_id == entry["account_id"])
                    & (m.Movement.dedupe_key == entry["dedupe_key"])
                )
            )
            .limit(1)
        )
        if taken is not None:
            raise ImportError_("E_BATCH_CONFLICT")
        category = entry["category_id"]
        if category is not None and session.get(m.Category, category) is None:
            category = None
        rule = entry["category_rule_id"]
        if rule is not None and session.get(m.CategoryRule, rule) is None:
            rule = None
        values: dict[str, Any] = {
            "id": entry["id"],
            "account_id": entry["account_id"],
            "instrument_id": None,
            "type": MovementType.ADJUSTMENT,
            "trade_date": date.fromisoformat(entry["trade_date"]),
            "value_date": (
                None if entry["value_date"] is None else date.fromisoformat(entry["value_date"])
            ),
            "seq": entry["seq"],
            "amount": Decimal(entry["amount"]),
            "currency": entry["currency"],
            "amount_base": (
                None if entry["amount_base"] is None else Decimal(entry["amount_base"])
            ),
            "description": entry["description"],
            "counterparty": entry["counterparty"],
            "category_id": category,
            "category_source": (
                None if category is None and rule is None else entry["category_source"]
            ),
            "category_rule_id": rule,
            "external_id": entry["external_id"],
            # not in what 1.0 saved
            "note": entry.get("note"),
            "extraordinary": entry.get("extraordinary"),
            "dedupe_key": entry["dedupe_key"],
            "import_batch_id": entry["import_batch_id"],
            "origin": m.MovementOrigin.PROFILE,
        }
        if values["category_source"] is not None:
            values["category_source"] = m.CategorySource(values["category_source"])
        session.execute(insert(m.Movement), [values])
        restored += 1
    return restored
