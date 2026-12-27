"""Stored side of the securities transfers of SPEC 6.8, shared by the import and the screen.

``stored_group_legs`` builds the eligible stored legs (6.8.1) with their value (6.8.2), window and
tolerance (6.8.5) and row order (6.8.4). ``record_group`` and ``record_group_dismissal`` write
``movement_match`` (kind ``security_transfer``) inside the caller's transaction, after the caller
has revalidated the group. Audit rows carry ids, enumerations and counts only. Nothing here logs.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from hashlib import sha256
from typing import Any, Final, Literal

from sqlalchemy import Select, func, not_, or_, select
from sqlalchemy.orm import Session

from app.core.calc.engine import STALE_FX_DAYS
from app.core.calc.model import FxMissing, FxSeries
from app.core.types import Actor, Money, MovementType, Units
from app.db import models as m
from app.db.audit import AuditAction, write_audit
from app.db.repository import base_currency, load_fx_series
from app.imports.match_original import MatchOriginal, MatchOriginalGroupLeg
from app.imports.newest import NewestFirst
from app.imports.profile import ImportProfile, TransfersSpec
from app.imports.transfer_groups import (
    GROUP_DEFAULT_DAYS,
    GROUP_DEFAULT_TOLERANCE_PCT,
    GroupProposal,
    SecurityLeg,
    ValueSource,
    legs_key,
)
from app.imports.types import ImportError_, SourceRef

MT = MovementType
PRICE_MAX_AGE_DAYS: Final = 7  # SPEC 5.3
_Q2: Final = Decimal("0.01")
_CHUNK: Final = 500

Window = tuple[int, Decimal]  # (max_days, tolerance_pct)


def _chunks[T](items: list[T]) -> Iterable[list[T]]:
    for i in range(0, len(items), _CHUNK):
        yield items[i : i + _CHUNK]


class Valuer:
    """Values of a leg (6.8.2): declared, else units x price, else the price of the day; and the
    value in the base currency."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self.base = base_currency(session)
        self._fx: FxSeries | None = None  # read only if a leg is in another currency
        self._prices: dict[tuple[int, date], tuple[Decimal, str] | None] = {}

    def _price_of_day(self, instrument_id: int, on: date) -> tuple[Decimal, str] | None:
        key = (instrument_id, on)
        if key not in self._prices:
            row = self._session.execute(
                select(m.Price.price, m.Instrument.currency)
                .join(m.Instrument, m.Instrument.id == m.Price.instrument_id)
                .where(
                    m.Price.instrument_id == instrument_id,
                    m.Price.needs_review.is_(False),
                    m.Price.on_date <= on,
                    m.Price.on_date >= on - timedelta(days=PRICE_MAX_AGE_DAYS),
                )
                .order_by(m.Price.on_date.desc())
                .limit(1)
            ).first()
            self._prices[key] = None if row is None else (row.price, row.currency)
        return self._prices[key]

    def read_prices(self, wanted: Select[*tuple[Any, ...]]) -> None:
        """Read together the prices of the day of every (instrument, date) of a query."""
        asked = wanted.distinct().subquery()
        last = (
            select(m.Price.id)
            .where(
                m.Price.instrument_id == asked.c.instrument_id,
                m.Price.needs_review.is_(False),
                m.Price.on_date <= asked.c.trade_date,
                m.Price.on_date >= func.date(asked.c.trade_date, f"-{PRICE_MAX_AGE_DAYS} days"),
            )
            .order_by(m.Price.on_date.desc())
            .limit(1)
            .correlate(asked)
            .scalar_subquery()
        )
        for instrument_id, on, price, currency in self._session.execute(
            select(asked.c.instrument_id, asked.c.trade_date, m.Price.price, m.Instrument.currency)
            .join(m.Instrument, m.Instrument.id == asked.c.instrument_id)
            .outerjoin(m.Price, m.Price.id == last)
        ):
            self._prices[(instrument_id, on)] = None if price is None else (price, currency)

    def value(
        self,
        *,
        declared: Decimal | None,
        units: Decimal,
        price: Decimal | None,
        currency: str,
        instrument_id: int | None,
        on: date,
    ) -> tuple[Money, ValueSource, str] | None:
        """(value, source, its currency), or None: the leg cannot take part in a group."""
        source: ValueSource = "estimated"
        if declared is not None:
            value, source = declared, "declared"
        elif price is not None:
            value = (abs(units) * price).quantize(_Q2, ROUND_HALF_EVEN)
        else:
            found = None if instrument_id is None else self._price_of_day(instrument_id, on)
            if found is None:
                return None
            value = (abs(units) * found[0]).quantize(_Q2, ROUND_HALF_EVEN)
            currency = found[1]
        return (value, source, currency) if value > 0 else None

    def to_base(self, value: Decimal, currency: str, on: date) -> Money | None:
        if currency == self.base:
            return value.quantize(_Q2, ROUND_HALF_EVEN)
        if self._fx is None:
            self._fx = load_fx_series(self._session, self.base)
        try:
            found_on, rate = self._fx.to_base(currency, on)
        except FxMissing:
            return None
        if (on - found_on).days > STALE_FX_DAYS:
            return None
        return (value * rate).quantize(_Q2, ROUND_HALF_EVEN)


def _taken_ids() -> list[object]:
    """Movements of an applied match or of a loan payment."""
    match = m.MovementMatch
    applied = match.status == m.MatchStatus.APPLIED
    return [
        select(match.first_id).where(applied),
        select(match.second_id).where(applied, match.second_id.is_not(None)),
        select(m.MovementMatchLeg.movement_id),
        select(m.LoanPaymentLink.movement_id).where(
            m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED
        ),
    ]


@dataclass(frozen=True, slots=True)
class StoredGroupLeg:
    leg: SecurityLeg
    signature: str  # binds a decision to what the user saw
    description: str | None


def leg_signature(leg: SecurityLeg, *, with_instrument: bool) -> str:
    """What must not change between the preview and the commit (6.8.8). The instrument of a row
    of the file may still be resolved after the decision, so it only counts for stored legs."""
    text = "|".join(
        (
            str(leg.account_id), leg.trade_date.isoformat(), format(leg.units.normalize(), "f"),
            format(leg.value.normalize(), "f"), leg.value_source, leg.currency,
            str(leg.instrument_id) if with_instrument else "",
        )
    )  # fmt: skip
    return sha256(text.encode()).hexdigest()[:16]


_Batches = list[int] | Select[*tuple[Any, ...]]  # the ids, or the query that gives them


def _profile_windows(session: Session, batches: Iterable[_Batches]) -> dict[int, Window]:
    """D and tau of the profile that imported each batch, if it is a ``transactions`` one."""
    out: dict[int, Window] = {}
    cache: dict[int, Window | None] = {}
    for chunk in batches:
        for batch_id, profile_id, text in session.execute(
            select(m.ImportBatch.id, m.ImportProfile.id, m.ImportProfile.yaml)
            .join(m.ImportProfile, m.ImportProfile.id == m.ImportBatch.profile_id)
            .where(m.ImportBatch.id.in_(chunk))
        ):
            if profile_id not in cache:
                try:
                    profile = ImportProfile.from_yaml(text)
                except ImportError_:
                    cache[profile_id] = None
                else:
                    spec = profile.transfers or TransfersSpec()
                    cache[profile_id] = (
                        (spec.max_days, spec.amount_tolerance_pct)
                        if profile.kind == "transactions"
                        else None
                    )
            window = cache[profile_id]
            if window is not None:
                out[batch_id] = window
    return out


def _row_positions(
    session: Session, batches: Iterable[_Batches], wanted: Select[*tuple[Any, ...]] | None = None
) -> dict[int, int]:
    """Position of each movement (or of the ``wanted``) among those of its batch, by id (the
    order of the file)."""
    out: dict[int, int] = {}
    for chunk in batches:
        ranked = (
            select(
                m.Movement.id.label("id"),
                func.row_number()
                .over(partition_by=m.Movement.import_batch_id, order_by=m.Movement.id)
                .label("position"),
            )
            .where(m.Movement.import_batch_id.in_(chunk))
            .subquery()
        )
        query = select(ranked.c.id, ranked.c.position)
        if wanted is not None:
            query = query.where(ranked.c.id.in_(wanted))
        for movement_id, position in session.execute(query):
            out[movement_id] = int(position)
    return out


def stored_group_legs(
    session: Session,
    *,
    valuer: Valuer,
    ids: Collection[int] | None = None,
    days: tuple[date, date] | None = None,
    limit: int | None = None,
    window: Window | None = None,
) -> tuple[list[StoredGroupLeg], bool]:
    """The eligible stored securities legs, and whether the query reached ``limit``.

    ``window``: D and tau for all of them (the import); None: those of the profile of the batch
    of each one (the screen, 6.8.5). Legs without a value are left out.
    """
    query = _leg_query(ids, days)
    if limit is not None:
        query = query.limit(limit)
    rows = session.execute(query).all()
    batches = list(_chunks(sorted({int(r.import_batch_id) for r in rows if _imported(r)})))
    positions = _row_positions(session, batches)
    windows = _profile_windows(session, batches) if window is None else {}
    legs = _legs_of(rows, valuer, positions, windows, window)
    return legs, limit is not None and len(rows) >= limit


def _imported(r: Any) -> bool:
    return r.origin is m.MovementOrigin.PROFILE and bool(r.import_batch_id)


class StoredGroupLegs:
    """``stored_group_legs`` of ``[start, end]`` for a scan in pieces, the newest first: the legs,
    their place in the file, the window of their profile and the prices of the day that they
    need are read once, not once for each piece or leg."""

    def __init__(self, session: Session, start: date, end: date) -> None:
        self._session = session
        self._query = _leg_query(None, (start, end))
        self._rows = NewestFirst(session, self._query)
        self._valuer = Valuer(session)
        self._read: tuple[dict[int, int], dict[int, Window]] | None = None

    @property
    def base(self) -> str:
        return self._valuer.base

    def window(self, start: date, end: date, limit: int) -> list[StoredGroupLeg] | None:
        """The legs of one piece; None with more than ``limit`` movements (nothing more can be
        asked for then)."""
        rows, full = self._rows.window(start, end, limit + 1)
        if full:
            return None
        if not rows:
            return []
        if self._read is None:
            self._read = self._read_once()
        return _legs_of(rows, self._valuer, *self._read, None)

    def _read_once(self) -> tuple[dict[int, int], dict[int, Window]]:
        mv = m.Movement
        legs = self._query.order_by(None).where(
            mv.origin == m.MovementOrigin.PROFILE, mv.import_batch_id.is_not(None)
        )
        batches = [legs.with_only_columns(mv.import_batch_id)]
        self._valuer.read_prices(
            self._query.order_by(None)
            .where(mv.transfer_value.is_(None), mv.price.is_(None))
            .with_only_columns(mv.instrument_id, mv.trade_date)
        )
        return (
            _row_positions(self._session, batches, legs.with_only_columns(mv.id)),
            _profile_windows(self._session, batches),
        )

    def close(self) -> None:
        self._rows.close()


def _leg_query(
    ids: Collection[int] | None, days: tuple[date, date] | None
) -> Select[*tuple[Any, ...]]:
    mv = m.Movement
    conditions = [
        mv.type.in_([MT.TRANSFER_IN, MT.TRANSFER_OUT]),
        mv.instrument_id.is_not(None),
        mv.units.is_not(None),
        mv.transfer_peer_id.is_(None),
        mv.origin != m.MovementOrigin.RECONCILIATION,
        m.Account.archived_at.is_(None),
        not_(or_(*(mv.id.in_(query) for query in _taken_ids()))),  # type: ignore[arg-type]
    ]
    if ids is not None:
        conditions.append(mv.id.in_(sorted(ids)))
    if days is not None:
        conditions += [mv.trade_date >= days[0], mv.trade_date <= days[1]]
    return (
        select(
            mv.id, mv.account_id, m.Account.institution_id, mv.instrument_id, mv.type,
            mv.trade_date, mv.units, mv.price, mv.transfer_value, mv.currency, mv.description,
            mv.import_batch_id, mv.origin,
        )
        .join(m.Account, m.Account.id == mv.account_id)
        .where(*conditions)
        .order_by(mv.id)
    )  # fmt: skip


def _legs_of(
    rows: Iterable[Any],
    valuer: Valuer,
    positions: Mapping[int, int],
    windows: Mapping[int, Window],
    window: Window | None,
) -> list[StoredGroupLeg]:
    default = (GROUP_DEFAULT_DAYS, GROUP_DEFAULT_TOLERANCE_PCT)
    out: list[StoredGroupLeg] = []
    for r in rows:
        outward = r.type is MT.TRANSFER_OUT
        if r.units == 0 or (r.units < 0) != outward:
            continue
        found = valuer.value(
            declared=r.transfer_value,
            units=r.units,
            price=r.price,
            currency=r.currency,
            instrument_id=r.instrument_id,
            on=r.trade_date,
        )
        if found is None:
            continue
        value, source, currency = found
        max_days, tolerance = window or windows.get(r.import_batch_id or 0, default)
        leg = SecurityLeg(
            ref=r.id,
            out=outward,
            account_id=r.account_id,
            institution_id=r.institution_id,
            instrument_id=r.instrument_id,
            trade_date=r.trade_date,
            units=r.units,
            value=value,
            value_source=source,
            currency=currency,
            value_base=valuer.to_base(value, currency, r.trade_date),
            order=(int(r.import_batch_id), 0, positions[r.id]) if _imported(r) else None,
            max_days=max_days,
            tolerance_pct=tolerance,
        )
        out.append(StoredGroupLeg(leg, leg_signature(leg, with_instrument=True), r.description))
    return out


def dismissed_group_keys(session: Session, ids: Collection[int] | None = None) -> set[str]:
    """``legs_key`` of the dismissed groups (of the single legs ``ids``, or all of them)."""
    match = m.MovementMatch
    query = select(match.legs_key).where(
        match.kind == m.MatchKind.SECURITY_TRANSFER, match.status == m.MatchStatus.DISMISSED
    )
    if ids is None:
        return {k for k in session.scalars(query) if k is not None}
    found: set[str] = set()
    for chunk in _chunks(sorted(ids)):
        found.update(
            k for k in session.scalars(query.where(match.first_id.in_(chunk))) if k is not None
        )
    return found


@dataclass(frozen=True, slots=True)
class GroupLegView:
    movement_id: int | None
    ref: SourceRef | None
    account_id: int
    instrument_id: int | None
    instrument_label: str | None  # text of the file (rows without a resolved instrument)
    trade_date: date
    type: MovementType
    units: Units
    value: Money
    value_source: ValueSource
    currency: str
    description: str | None


# --------------------------------------------------------------------------- writing


def _actor_text(actor: Actor) -> str:
    return f"{actor.kind}:{actor.id}" if actor.id else actor.kind


def audit_group(
    session: Session,
    action: AuditAction,
    row: m.MovementMatch,
    movement_ids: list[int],
    origin: Literal["import", "screen"],
    batch_id: int | None,
    actor: Actor,
) -> None:
    write_audit(
        session.connection(),
        action,
        object_type="movement_match",
        object_id=row.id,
        detail={
            "kind": "security_transfer",
            "shape": row.shape,
            "quality": row.quality,
            "legs": len(movement_ids),
            "movement_ids": movement_ids,
            "origin": origin,
            "batch_id": batch_id,
        },
        actor=actor,
    )


def record_group(
    session: Session,
    group: GroupProposal,
    *,
    movement_of: Callable[[object], int],
    sources: Mapping[object, ValueSource],
    batch_id: int | None,
    origin: Literal["import", "screen"],
    actor: Actor,
) -> m.MovementMatch:
    """Write an ``applied`` security_transfer with its legs and frozen weights (6.8.8 step 3).

    ``movement_of`` gives the movement id of a side of the group; ``sources`` where the value of
    each side came from. The legs lose their ``cost_override`` (kept in ``original``).
    """
    single = movement_of(group.key.single)
    many = [movement_of(ref) for ref in group.key.many]
    every = [single, *many]
    originals: list[MatchOriginalGroupLeg] = []
    for movement_id in every:
        movement = session.get(m.Movement, movement_id)
        if movement is None or movement.transfer_peer_id is not None:
            raise ImportError_("E_MATCH_STALE")
        originals.append(
            MatchOriginalGroupLeg(id=movement_id, cost_override=movement.cost_override)
        )
        movement.cost_override = None
    row = m.MovementMatch(
        kind=m.MatchKind.SECURITY_TRANSFER,
        status=m.MatchStatus.APPLIED,
        first_id=single,
        original=MatchOriginal(group=originals).model_dump_json(),
        import_batch_id=batch_id,
        created_by=_actor_text(actor),
        shape=group.key.shape,
        quality=group.quality,
        compare_currency=group.compare_currency,
        residual=group.residual,
        legs_key=legs_key(every),
    )
    session.add(row)
    session.flush()
    out_first = group.key.shape == "one_to_many"
    own = sum(group.weights, Decimal(0)) - group.residual  # the value of the single leg
    weighted = [(group.key.single, single, own)]
    weighted += list(zip(group.key.many, many, group.weights, strict=True))
    for ordinal, (ref, movement_id, weight) in enumerate(weighted):
        session.add(
            m.MovementMatchLeg(
                match_id=row.id,
                movement_id=movement_id,
                role="out" if (ordinal == 0) == out_first else "in",
                ordinal=ordinal,
                weight=weight,
                value_source=sources[ref],
            )
        )
    session.flush()
    audit_group(session, AuditAction.MATCH_APPLY, row, every, origin, batch_id, actor)
    return row


def record_group_dismissal(
    session: Session,
    group: GroupProposal,
    *,
    movement_of: Callable[[object], int],
    batch_id: int | None,
    origin: Literal["import", "screen"],
    actor: Actor,
) -> bool:
    """Write a ``dismissed`` row (only ``legs_key``); False if it was already there."""
    single = movement_of(group.key.single)
    every = [single, *(movement_of(ref) for ref in group.key.many)]
    key = legs_key(every)
    match = m.MovementMatch
    known = session.execute(
        select(match.id).where(
            match.kind == m.MatchKind.SECURITY_TRANSFER,
            match.status == m.MatchStatus.DISMISSED,
            match.first_id == single,
            match.legs_key == key,
        )
    ).first()
    if known is not None:
        return False
    row = match(
        kind=m.MatchKind.SECURITY_TRANSFER,
        status=m.MatchStatus.DISMISSED,
        first_id=single,
        import_batch_id=batch_id,
        created_by=_actor_text(actor),
        shape=group.key.shape,
        quality=group.quality,
        legs_key=key,
    )
    session.add(row)
    session.flush()
    audit_group(session, AuditAction.MATCH_DISMISS, row, every, origin, batch_id, actor)
    return True
