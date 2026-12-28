"""The stored movements that can take part in an internal match (SPEC 6.6.1), and the pairs that
were already decided about them. Read only; nothing here logs.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import cache
from hashlib import sha256
from typing import Any, Final, Literal

from sqlalchemy import ColumnElement, Select, not_, or_, select
from sqlalchemy.orm import Session

from app.core.calc.engine import STALE_FX_DAYS
from app.core.calc.model import FxMissing
from app.core.types import Money, MovementType
from app.db import models as m
from app.db.models import MovementOrigin
from app.db.repository import EcbFxSeries, base_currency, load_fx_series
from app.imports.match_original import MatchError
from app.imports.matching import (
    CashLeg,
    InvestmentOp,
    MatchKey,
    MatchKind,
)
from app.imports.newest import NewestFirst
from app.imports.types import SourceRef

_CHUNK: Final = 500
_ZERO: Final = Decimal(0)
_CENTS4: Final = Decimal("0.0001")
MT = MovementType
_Convert = Callable[[Decimal, str, date], tuple[tuple[str, Money], ...]]


@dataclass(frozen=True, slots=True)
class FileRowInfo:
    """A row of an import preview that takes part in a pair, as the import service knows it.

    ``type``, ``category`` and the rest are what the row would be written with **without** the
    match; ``dedupe_key`` and ``seq`` are those of the movement (only used if the line is
    absorbed). The preview and the commit build it from the assembled items.
    """

    account_id: int
    trade_date: date
    value_date: date | None
    amount: Money
    currency: str
    type: MovementType
    description: str | None
    counterparty: str | None
    external_id: str | None
    dedupe_key: str | None
    seq: int
    category_id: int | None
    category_source: Literal["manual", "rule"] | None
    category_rule_id: int | None

    def leg(self, ref: SourceRef) -> CashLeg:
        return CashLeg(
            ref, self.account_id, self.trade_date, self.amount, self.currency, self.value_date
        )


# --------------------------------------------------------------------------- stored universe


@dataclass(frozen=True, slots=True)
class StoredLeg:
    leg: CashLeg
    type: MovementType
    category_id: int | None

    def signature(self) -> str:
        x = self.leg
        text = "|".join(
            (
                str(x.ref), str(x.account_id), x.trade_date.isoformat(), format(x.amount, "f"),
                x.currency, self.type.value, str(self.category_id),
            )
        )  # fmt: skip
        return sha256(text.encode()).hexdigest()[:16]


@dataclass(frozen=True, slots=True)
class StoredOp:
    op: InvestmentOp
    type: MovementType

    def signature(self) -> str:
        x = self.op
        text = "|".join(
            (
                str(x.movement_id), str(x.account_id), x.trade_date.isoformat(),
                format(x.amount, "f"), x.currency, self.type.value, str(x.pocket_account_id),
                str(x.linkable),
            )
        )  # fmt: skip
        return sha256(text.encode()).hexdigest()[:16]


def _applied(column: Any) -> ColumnElement[bool]:
    """``column`` is a movement that is part of an applied match, is linked to a loan
    payment (5.13.7), opens or closes a deposit (5.14) or is in an advance to justify (16.3.10):
    none can take part in a new match."""
    return or_(
        column.in_(select(m.Deposit.open_movement_id)),
        column.in_(
            select(m.Deposit.close_movement_id).where(m.Deposit.close_movement_id.is_not(None))
        ),
        column.in_(
            select(m.LoanPaymentLink.movement_id).where(
                m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED
            )
        ),
        column.in_(
            select(m.MovementMatch.first_id).where(m.MovementMatch.status == m.MatchStatus.APPLIED)
        ),
        column.in_(
            select(m.MovementMatch.second_id).where(
                m.MovementMatch.status == m.MatchStatus.APPLIED,
                m.MovementMatch.second_id.is_not(None),
            )
        ),
        column.in_(select(m.MovementMatchLeg.movement_id)),  # legs of an applied group
        column.in_(select(m.AdvanceItem.movement_id)),
    )


def _leg_conditions() -> list[ColumnElement[bool]]:
    """Conditions 1 to 4 of an eligible cash leg (6.6.1)."""
    return [
        m.Movement.type.in_([MT.CONTRIBUTION, MT.WITHDRAWAL]),
        m.Movement.instrument_id.is_(None),
        m.Movement.amount != _ZERO,
        m.Account.cash_tracking.is_(True),
        m.Account.settlement_account_id.is_(None),
        m.Account.archived_at.is_(None),
        m.Movement.cash_account_id.is_(None),
        # a manual income or expense category is the user's decision: not eligible (condition 3)
        or_(
            m.Movement.category_id.is_(None),
            m.Movement.category_source != m.CategorySource.MANUAL,
            m.Category.kind == m.CategoryKindEnum.INTERNAL,
        ),
        m.Movement.transfer_peer_id.is_(None),
        m.Movement.origin != MovementOrigin.RECONCILIATION,
        not_(_applied(m.Movement.id)),
    ]


def _op_conditions() -> list[ColumnElement[bool]]:
    return [
        m.Movement.type.in_([MT.BUY, MT.SELL]),
        m.Movement.instrument_id.is_not(None),
        m.Movement.amount != _ZERO,
        not_(_applied(m.Movement.id)),
    ]


def _scope(
    conditions: list[ColumnElement[bool]],
    ids: Collection[int] | None,
    amounts: Collection[Decimal] | None,
    days: tuple[date, date] | None,
) -> list[ColumnElement[bool]]:
    out = list(conditions)
    if ids is not None:
        out.append(m.Movement.id.in_(sorted(ids)))
    if amounts is not None:
        out.append(m.Movement.amount.in_(sorted(amounts)))
    if days is not None:
        out.append(m.Movement.trade_date >= days[0])
        out.append(m.Movement.trade_date <= days[1])
    return out


def stored_legs(
    session: Session,
    *,
    ids: Collection[int] | None = None,
    amounts: Collection[Decimal] | None = None,
    days: tuple[date, date] | None = None,
    limit: int | None = None,
) -> list[StoredLeg]:
    """The stored movements that are eligible cash legs (6.6.1), optionally narrowed.

    ``amounts`` compares the stored text (4.1), so the values must be quantized to 4 decimals.
    """
    query = _leg_query(ids, amounts, days)
    if limit is not None:
        query = query.limit(limit)
    return [_stored_leg(r) for r in session.execute(query)]


def _leg_query(
    ids: Collection[int] | None,
    amounts: Collection[Decimal] | None,
    days: tuple[date, date] | None,
) -> Select[*tuple[Any, ...]]:
    return (
        select(
            m.Movement.id,
            m.Movement.account_id,
            m.Movement.trade_date,
            m.Movement.amount,
            m.Movement.currency,
            m.Movement.type,
            m.Movement.category_id,
            m.Movement.value_date,
        )
        .join(m.Account, m.Account.id == m.Movement.account_id)
        .outerjoin(m.Category, m.Category.id == m.Movement.category_id)
        .where(*_scope(_leg_conditions(), ids, amounts, days))
        .order_by(m.Movement.id)
    )


def _stored_leg(r: Any) -> StoredLeg:
    leg = CashLeg(r.id, r.account_id, r.trade_date, r.amount, r.currency, r.value_date)
    return StoredLeg(leg, r.type, r.category_id)


def stored_ops(
    session: Session,
    *,
    ids: Collection[int] | None = None,
    amounts: Collection[Decimal] | None = None,
    days: tuple[date, date] | None = None,
    limit: int | None = None,
    not_in: str | None = None,
) -> list[StoredOp]:
    """The stored buys and sells that are eligible operations (6.6.1), with their cash pocket."""
    query = _op_query(ids, amounts, days)
    if not_in is not None:
        query = query.where(m.Movement.currency != not_in)
    if limit is not None:
        query = query.limit(limit)
    converted = _converter(session)
    return [_stored_op(r, converted) for r in session.execute(query).all()]


def _op_query(
    ids: Collection[int] | None,
    amounts: Collection[Decimal] | None,
    days: tuple[date, date] | None,
) -> Select[*tuple[Any, ...]]:
    return (
        select(
            m.Movement.id,
            m.Movement.account_id,
            m.Movement.trade_date,
            m.Movement.amount,
            m.Movement.currency,
            m.Movement.type,
            m.Movement.cash_account_id,
            m.Account.cash_tracking,
            m.Account.settlement_account_id,
        )
        .join(m.Account, m.Account.id == m.Movement.account_id)
        .where(*_scope(_op_conditions(), ids, amounts, days))
        .order_by(m.Movement.id)
    )


def _stored_op(r: Any, converted: _Convert) -> StoredOp:
    if r.cash_account_id is not None:
        pocket: int | None = r.cash_account_id
    elif r.settlement_account_id is not None:
        pocket = r.settlement_account_id
    elif r.cash_tracking:
        pocket = r.account_id
    else:
        pocket = None
    linkable = r.cash_account_id is None and not r.cash_tracking and r.settlement_account_id is None
    return StoredOp(
        InvestmentOp(
            r.id,
            r.account_id,
            r.trade_date,
            r.amount,
            r.currency,
            pocket,
            linkable,
            converted(r.amount, r.currency, r.trade_date),
        ),
        r.type,
    )


def _converter(session: Session) -> _Convert:
    """An amount in every other cash currency at the rate of its date; nothing without a recent
    rate. The rates are read only when some operation and account differ in currency."""
    cash = set(session.scalars(select(m.Account.currency).distinct()))

    @cache
    def rates() -> tuple[str, EcbFxSeries]:
        base = base_currency(session)
        return base, load_fx_series(session, base)

    def rate(currency: str, on: date) -> Decimal | None:
        base, fx = rates()
        if currency == base:
            return Decimal(1)
        try:
            found_on, value = fx.to_base(currency, on)
        except FxMissing:
            return None
        return value if (on - found_on).days <= STALE_FX_DAYS else None

    def convert(amount: Decimal, currency: str, on: date) -> tuple[tuple[str, Money], ...]:
        others = sorted(cash - {currency})
        if not others:
            return ()
        source = rate(currency, on)
        out: list[tuple[str, Money]] = []
        for other in others:
            target = rate(other, on)
            if source is not None and target is not None:
                out.append((other, (amount * source / target).quantize(_CENTS4)))
        return tuple(out)

    return convert


class Universe:
    """The eligible legs and operations of ``[start, end]`` for a scan in pieces, the newest
    piece first: one query of each kind, and one of the dismissed pairs, for all the pieces."""

    def __init__(self, session: Session, start: date, end: date) -> None:
        self._session = session
        self._legs = NewestFirst(session, _leg_query(None, None, (start, end)))
        self._ops = NewestFirst(session, _op_query(None, None, (start, end)))
        self._converted = _converter(session)
        self._dismissed: set[MatchKey] | None = None

    def window(
        self, start: date, end: date, limit: int
    ) -> tuple[list[StoredLeg], list[StoredOp]] | None:
        """What is in one piece; None with more than ``limit`` movements (nothing more can be
        asked for then)."""
        legs, many_legs = self._legs.window(start, end, limit + 1)
        ops, many_ops = ([], True) if many_legs else self._ops.window(start, end, limit + 1)
        if many_legs or many_ops or len(legs) + len(ops) > limit:
            return None
        return [_stored_leg(r) for r in legs], [_stored_op(r, self._converted) for r in ops]

    def dismissed(self) -> set[MatchKey]:
        if self._dismissed is None:
            self._dismissed = dismissed_pairs(self._session)
        return self._dismissed

    def close(self) -> None:
        self._legs.close()
        self._ops.close()


# --------------------------------------------------------------------------- pairs already decided


def _chunks[T](items: Sequence[T], size: int = _CHUNK) -> Iterable[Sequence[T]]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def dismissed_pairs(session: Session, ids: Collection[int] | None = None) -> set[MatchKey]:
    """The dismissed pairs (of the movements ``ids``, or all of them)."""
    query = select(m.MovementMatch.kind, m.MovementMatch.first_id, m.MovementMatch.second_id).where(
        m.MovementMatch.status == m.MatchStatus.DISMISSED, m.MovementMatch.second_id.is_not(None)
    )
    found: set[MatchKey] = set()
    batches: Iterable[Sequence[int] | None] = [None] if ids is None else _chunks(sorted(ids))
    for chunk in batches:
        scoped = (
            query
            if chunk is None
            else query.where(
                or_(m.MovementMatch.first_id.in_(chunk), m.MovementMatch.second_id.in_(chunk))
            )
        )
        for kind, first, second in session.execute(scoped):
            if second is not None:
                found.add(MatchKey(_kind(kind), first, second))
    return found


def _kind(kind: m.MatchKind) -> MatchKind:
    """The kind of a pair; a ``security_transfer`` is not one and is handled apart."""
    if kind is m.MatchKind.SECURITY_TRANSFER:  # pragma: no cover - callers branch before
        raise MatchError("E_MATCH_NOT_FOUND")
    return "transfer" if kind is m.MatchKind.TRANSFER else "charge"


def tombstone_set(session: Session, account_ids: AbstractSet[int]) -> set[tuple[int, str]]:
    """(account, dedupe key) of the lines absorbed by applied charges of those accounts."""
    found: set[tuple[int, str]] = set()
    for chunk in _chunks(sorted(account_ids)):
        for account_id, key in session.execute(
            select(m.MovementMatch.absorbed_account_id, m.MovementMatch.absorbed_dedupe_key).where(
                m.MovementMatch.status == m.MatchStatus.APPLIED,
                m.MovementMatch.absorbed_dedupe_key.is_not(None),
                m.MovementMatch.absorbed_account_id.in_(chunk),
            )
        ):
            if account_id is not None and key is not None:
                found.add((account_id, key))
    return found
