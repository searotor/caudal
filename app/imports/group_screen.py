"""Securities transfers on the screen "Posibles traspasos" (SPEC 6.8.9, 6.8.11).

Scan, stored groups, "Componer a mano", apply and dismiss, always over stored movements. The
detector is ``app.imports.transfer_groups`` and the writes are ``app.imports.group_store``; the
caller (``MatchService``) owns the roles, the transaction and the cache. Everything is bounded:
the universe by ``SCAN_MAX``, the search by the node budgets. Nothing here logs.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from hashlib import sha256
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.types import Actor, Money, MovementType
from app.db import models as m
from app.imports.group_store import (
    GroupLegView,
    StoredGroupLeg,
    StoredGroupLegs,
    Valuer,
    dismissed_group_keys,
    record_group,
    record_group_dismissal,
    stored_group_legs,
)
from app.imports.match_original import MatchError
from app.imports.matching import SCAN_MAX
from app.imports.transfer_groups import (
    GROUP_MAX_DAYS,
    GroupKey,
    GroupProposal,
    GroupQuality,
    GroupShape,
    candidates_for,
    find_transfer_groups,
    group_relation,
    legs_key,
)
from app.imports.types import ImportError_

_Q2: Final = Decimal("0.01")
_Q4: Final = Decimal("0.0001")
_HUNDRED: Final = Decimal(100)
_CHUNK: Final = 500
_DOUBTFUL: Final = ("estimated", "cross", "manual")


@dataclass(frozen=True, slots=True)
class GroupRow:
    """A group as the screens show it. ``many`` is empty in a dismissed row (only ``legs_key``
    is stored), and ``weights`` are in ``compare_currency``, parallel to ``many``."""

    shape: GroupShape
    quality: GroupQuality
    doubtful: bool
    by_row_order: bool
    single: GroupLegView
    many: tuple[GroupLegView, ...]
    weights: tuple[Money, ...]
    compare_currency: str | None
    residual: Money | None
    residual_pct: Decimal | None
    days: int
    key: GroupKey | None = None  # None for stored rows
    signature: str | None = None  # of what the user saw: sent back by ``apply``
    match_id: int | None = None
    created_at: str | None = None
    origin: str | None = None  # import | screen


@dataclass(frozen=True, slots=True)
class AmbiguousGroup:
    single: GroupLegView
    options: tuple[GroupRow, ...]
    limited: bool


@dataclass(frozen=True, slots=True)
class GroupScan:
    proposals: Sequence[GroupRow] = ()  # the normal ones first, then the doubtful ones
    ambiguous: Sequence[AmbiguousGroup] = ()
    truncated: bool = False  # the node budget ran out (W_SCAN_TRUNCATED)
    too_many: bool = False  # more movements than the screen compares


def leg_view(stored: StoredGroupLeg) -> GroupLegView:
    leg = stored.leg
    movement_id = leg.ref if isinstance(leg.ref, int) else None
    return GroupLegView(
        movement_id,
        None,
        leg.account_id,
        leg.instrument_id,
        None,
        leg.trade_date,
        MovementType.TRANSFER_OUT if leg.out else MovementType.TRANSFER_IN,
        leg.units,
        leg.value,
        leg.value_source,
        leg.currency,
        stored.description,
    )


def _signature(legs: Sequence[StoredGroupLeg], quality: str) -> str:
    text = "|".join([*(x.signature for x in legs), quality])
    return sha256(text.encode("ascii")).hexdigest()[:16]


def _row(group: GroupProposal, by_id: Mapping[int, StoredGroupLeg]) -> GroupRow:
    refs = [r for r in (group.key.single, *group.key.many) if isinstance(r, int)]
    legs = [by_id[r] for r in refs]
    return GroupRow(
        shape=group.key.shape,
        quality=group.quality,
        doubtful=group.doubtful,
        by_row_order=group.by_row_order,
        single=leg_view(legs[0]),
        many=tuple(leg_view(x) for x in legs[1:]),
        weights=group.weights,
        compare_currency=group.compare_currency,
        residual=group.residual,
        residual_pct=group.residual_pct,
        days=group.days,
        key=group.key,
        signature=_signature(legs, group.quality),
    )


_MARGIN: Final = timedelta(days=GROUP_MAX_DAYS)


class GroupUniverse:
    """The securities legs of ``[start, end]`` for a scan in pieces, the newest piece first: what
    a piece needs is read once for all of them."""

    def __init__(self, session: Session, start: date, end: date) -> None:
        self._legs = StoredGroupLegs(session, start - _MARGIN, end + _MARGIN)
        self._dismissed = dismissed_group_keys(session)

    def scan(self, start: date, end: date, *, room: int) -> GroupScan:
        """The proposals and ambiguous legs of one piece; the candidates are looked for 31 days
        around it. ``room``: what is left of ``SCAN_MAX``."""
        stored = self._legs.window(start - _MARGIN, end + _MARGIN, room)
        if stored is None:
            return GroupScan(too_many=True)
        return _scan_legs(stored, self._dismissed, self._legs.base, start, end)

    def close(self) -> None:
        self._legs.close()


def scan_groups(session: Session, start: date, end: date, *, room: int) -> GroupScan:
    """One piece alone."""
    with closing(GroupUniverse(session, start, end)) as universe:
        return universe.scan(start, end, room=room)


def _scan_legs(
    stored: Sequence[StoredGroupLeg], dismissed: set[str], base: str, start: date, end: date
) -> GroupScan:
    by_id = {x.leg.ref: x for x in stored if isinstance(x.leg.ref, int)}
    result = find_transfer_groups([x.leg for x in stored], dismissed=dismissed, base_currency=base)
    if result.truncated:
        return GroupScan(truncated=True)

    def inside(ref: object) -> bool:
        return isinstance(ref, int) and start <= by_id[ref].leg.trade_date <= end

    def order(ref: object) -> tuple[date, int]:
        number = ref if isinstance(ref, int) else 0
        return (by_id[number].leg.trade_date, number)

    chosen = sorted(
        (g for g in result.proposals if inside(g.key.single)),
        key=lambda g: (g.doubtful, order(g.key.single)),
    )
    ambiguous = sorted(
        (a for a in result.ambiguous if inside(a.single)), key=lambda a: order(a.single)
    )
    return GroupScan(
        [_row(g, by_id) for g in chosen],
        [
            AmbiguousGroup(
                leg_view(by_id[a.single]),
                tuple(_row(g, by_id) for g in a.options),
                a.limited,
            )
            for a in ambiguous
            if isinstance(a.single, int)
        ],
    )


# --------------------------------------------------------------------------- stored rows


def stored_rows(session: Session, matches: Sequence[m.MovementMatch]) -> list[GroupRow]:
    """Applied and dismissed ``security_transfer`` rows described, in the given order."""
    if not matches:
        return []
    legs: dict[int, list[m.MovementMatchLeg]] = {row.id: [] for row in matches}
    ids = sorted(legs)
    for i in range(0, len(ids), _CHUNK):
        for leg in session.scalars(
            select(m.MovementMatchLeg)
            .where(m.MovementMatchLeg.match_id.in_(ids[i : i + _CHUNK]))
            .order_by(m.MovementMatchLeg.match_id, m.MovementMatchLeg.ordinal)
        ):
            legs[leg.match_id].append(leg)
    wanted = sorted(
        {x.movement_id for v in legs.values() for x in v} | {r.first_id for r in matches}
    )
    movements: dict[int, m.Movement] = {}
    for i in range(0, len(wanted), _CHUNK):
        for mv in session.scalars(
            select(m.Movement).where(m.Movement.id.in_(wanted[i : i + _CHUNK]))
        ):
            movements[mv.id] = mv
    valuer = Valuer(session)

    def view(mv: m.Movement, value: Money, source: str, currency: str) -> GroupLegView:
        return GroupLegView(
            mv.id,
            None,
            mv.account_id,
            mv.instrument_id,
            None,
            mv.trade_date,
            mv.type,
            mv.units or Decimal(0),
            value,
            "declared" if source == "declared" else "estimated",
            currency,
            mv.description,
        )

    out: list[GroupRow] = []
    for row in matches:
        own = legs[row.id]
        shape: GroupShape = "one_to_many" if row.shape == "one_to_many" else "many_to_one"
        quality = _quality(row.quality)
        currency = row.compare_currency
        first = movements[row.first_id]
        if own:  # applied
            head, many = own[0], own[1:]
            shown = currency or first.currency
            single = view(first, head.weight, head.value_source, shown)
            views = tuple(
                view(movements[x.movement_id], x.weight, x.value_source, shown) for x in many
            )
            weights = tuple(x.weight for x in many)
        else:  # dismissed: only the single leg is known
            found = valuer.value(
                declared=first.transfer_value,
                units=first.units or Decimal(0),
                price=first.price,
                currency=first.currency,
                instrument_id=first.instrument_id,
                on=first.trade_date,
            )
            value, source, shown = found or (Decimal(0), "estimated", first.currency)
            single = view(first, value, source, shown)
            views, weights = (), ()
        percent = None
        if row.residual is not None and own and own[0].weight > 0:
            percent = (abs(row.residual) * _HUNDRED / own[0].weight).quantize(_Q4, ROUND_HALF_EVEN)
        out.append(
            GroupRow(
                shape=shape,
                quality=quality,
                doubtful=quality in _DOUBTFUL or (quality == "near" and len(views) >= 2),
                by_row_order=False,
                single=single,
                many=views,
                weights=weights,
                compare_currency=currency,
                residual=row.residual,
                residual_pct=percent,
                days=max((abs((x.trade_date - first.trade_date).days) for x in views), default=0),
                match_id=row.id,
                created_at=row.created_at,
                origin="import" if row.import_batch_id else "screen",
            )
        )
    return out


def _quality(value: str | None) -> GroupQuality:
    if value == "exact":
        return "exact"
    if value == "near":
        return "near"
    if value == "estimated":
        return "estimated"
    return "cross" if value == "cross" else "manual"


# --------------------------------------------------------------------------- composing and writing


def compose(session: Session, single_id: int) -> tuple[GroupLegView, tuple[GroupLegView, ...]]:
    """«Componer a mano»: the single leg and at most 50 candidates of its entity within 31
    days. ``E_MATCH_NOT_ELIGIBLE`` if the movement cannot head a group."""
    valuer = Valuer(session)
    head, _ = stored_group_legs(session, valuer=valuer, ids=[single_id])
    if not head:
        raise MatchError("E_MATCH_NOT_ELIGIBLE")
    margin = timedelta(days=GROUP_MAX_DAYS)
    day = head[0].leg.trade_date
    stored, full = stored_group_legs(
        session, valuer=valuer, days=(day - margin, day + margin), limit=SCAN_MAX + 1
    )
    if full:
        raise MatchError("E_SCAN_RANGE")
    by_id = {x.leg.ref: x for x in stored}
    found = candidates_for(head[0].leg, [x.leg for x in stored])
    return leg_view(head[0]), tuple(leg_view(by_id[c.ref]) for c in found)


def _group_of(
    session: Session, key: GroupKey, *, composed: bool = False
) -> tuple[GroupProposal, list[StoredGroupLeg]]:
    """The group ``key`` names, revalidated against what is stored now. ``composed`` by hand: the
    class is ``manual`` unless exact (6.8.9); else its automatic class if it has one."""
    refs = [key.single, *key.many]
    ids = [r for r in refs if isinstance(r, int)]
    if len(ids) != len(refs):
        raise ImportError_("E_RANGE", "key")
    valuer = Valuer(session)
    stored, _ = stored_group_legs(session, valuer=valuer, ids=ids)
    by_id = {x.leg.ref: x for x in stored}
    if any(i not in by_id for i in ids):
        raise MatchError("E_MATCH_NOT_ELIGIBLE")
    legs = [by_id[i] for i in ids]
    single, many = legs[0].leg, [x.leg for x in legs[1:]]
    found = group_relation(single, many, manual=composed, base_currency=valuer.base)
    if isinstance(found, str) and not composed:
        found = group_relation(single, many, manual=True, base_currency=valuer.base)
    if isinstance(found, str):
        raise MatchError(found)
    if found.key.shape != key.shape:
        raise MatchError("E_GROUP_INVALID")
    return found, legs


def apply_group_in(
    session: Session,
    key: GroupKey,
    *,
    ack: bool,
    signature: str | None,
    actor: Actor,
    touched: dict[int, date],
) -> int:
    """Apply a group of stored movements (a pair too) as ``security_transfer``. Without the
    ``signature`` of a proposal row the group was composed by hand."""
    by_hand = signature is None
    group, legs = _group_of(session, key, composed=by_hand)
    if signature is not None and signature != _signature(legs, group.quality):
        raise MatchError("E_MATCH_STALE")
    if group.doubtful and not ack:
        raise MatchError("E_GROUP_NEEDS_ACK")
    ids = [int(x.leg.ref) for x in legs if isinstance(x.leg.ref, int)]
    for old in session.scalars(
        select(m.MovementMatch).where(
            m.MovementMatch.kind == m.MatchKind.SECURITY_TRANSFER,
            m.MovementMatch.status == m.MatchStatus.DISMISSED,
            m.MovementMatch.first_id == ids[0],
            m.MovementMatch.legs_key == legs_key(ids),
        )
    ):
        session.delete(old)  # an acceptance replaces the dismissal of the same group
    session.flush()
    row = record_group(
        session,
        group,
        movement_of=_movement_id,
        sources={x.leg.ref: x.leg.value_source for x in legs},
        batch_id=None,
        origin="screen",
        actor=actor,
    )
    for x in legs:
        day = touched.get(x.leg.account_id, x.leg.trade_date)
        touched[x.leg.account_id] = min(day, x.leg.trade_date)
    return row.id


def _dismissed_id(session: Session, single_id: int, key: str) -> int | None:
    return session.scalar(
        select(m.MovementMatch.id).where(
            m.MovementMatch.kind == m.MatchKind.SECURITY_TRANSFER,
            m.MovementMatch.status == m.MatchStatus.DISMISSED,
            m.MovementMatch.first_id == single_id,
            m.MovementMatch.legs_key == key,
        )
    )


def dismiss_group_in(session: Session, key: GroupKey, *, actor: Actor) -> int:
    """Dismiss a group of stored movements. Idempotent; returns the id of the row."""
    ids: Collection[int] = [r for r in (key.single, *key.many) if isinstance(r, int)]
    if len(ids) != len(key.many) + 1 or not isinstance(key.single, int):
        raise ImportError_("E_RANGE", "key")
    known = _dismissed_id(session, key.single, legs_key(ids))
    if known is not None:
        return known
    group, _legs = _group_of(session, key)
    record_group_dismissal(
        session, group, movement_of=_movement_id, batch_id=None, origin="screen", actor=actor
    )
    found = _dismissed_id(session, key.single, legs_key(ids))
    if found is None:  # pragma: no cover - just written
        raise MatchError("E_MATCH_NOT_FOUND")
    return found


def _movement_id(ref: object) -> int:
    if not isinstance(ref, int):  # pragma: no cover - checked by the callers
        raise ImportError_("E_RANGE", "key")
    return ref
