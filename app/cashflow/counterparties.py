"""Groups of texts that are the same counterparty (SPEC 16.2.7). Only keys are stored."""

from __future__ import annotations

from collections.abc import Sequence

from sqlalchemy.orm import Session


def effective_groups(session: Session) -> dict[str, int]:
    """`text_key` -> group id, for the keys that are in a group."""
    raise NotImplementedError


def movement_ids_for(
    session: Session,
    secret: bytes,
    *,
    text_key: str | None,
    group_id: int | None,
    ids: Sequence[int],
) -> list[int]:
    """Those of ``ids`` whose text is ``text_key`` or belongs to ``group_id``."""
    raise NotImplementedError
