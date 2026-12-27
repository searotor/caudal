"""``movement_match.original`` and the error of the matches (SPEC 6.6.5, 6.8.13).

Kept apart so that the pairs (``matches``) and the securities groups (``group_store``) share them.
"""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.core.types import Money, MovementType
from app.imports.types import ImportError_


class MatchError(ImportError_):
    """A closed code: E_MATCH_STALE, E_MATCH_NOT_ELIGIBLE, E_MATCH_NOT_FOUND, E_SCAN_RANGE,
    E_MOVEMENT_HAS_MATCH, E_BATCH_HAS_MATCHES, E_MOVEMENT_HAS_DEPOSIT."""


# --------------------------------------------------------------------------- original (6.6.5)


class MatchOriginalLeg(BaseModel):
    """A leg before it was converted (a ``transfer``): what undo restores."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: int | None
    type: MovementType
    category_id: int | None
    category_source: Literal["manual", "rule"] | None
    category_rule_id: int | None


class AbsorbedLine(BaseModel):
    """The statement line a ``charge`` absorbed, whole: undo inserts it again."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: int | None
    account_id: int
    type: MovementType
    trade_date: date
    value_date: date | None
    seq: int
    amount: Money
    currency: str
    amount_base: Money | None
    fee: Money | None
    tax: Money | None
    description: str | None
    counterparty: str | None
    category_id: int | None
    category_source: Literal["manual", "rule"] | None
    category_rule_id: int | None
    external_id: str | None
    dedupe_key: str | None
    import_batch_id: int | None
    origin: Literal["manual", "profile", "portfolio_performance"]
    note: str | None = None
    extraordinary: Literal["yes", "no"] | None = None


class RestatedOp(BaseModel):
    """An operation in another currency than the line that paid it, before it was restated in
    the currency of the line."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    amount: Money
    currency: str
    amount_base: Money | None
    fee: Money | None
    tax: Money | None


class MatchOriginalGroupLeg(BaseModel):
    """A leg of a ``security_transfer`` with the ``cost_override`` it had (6.8.13)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: int
    cost_override: Money | None


class MatchOriginal(BaseModel):
    """``movement_match.original`` (at most 8 KiB serialized)."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    legs: list[MatchOriginalLeg] = []
    cash_account_id: int | None = None
    absorbed: AbsorbedLine | None = None
    restated: RestatedOp | None = None
    group: list[MatchOriginalGroupLeg] = []  # security_transfer: 0 or 2 to 13 legs
