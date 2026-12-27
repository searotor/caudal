"""Writing prices with the precedence and review rules of SPEC 4.2 and 7.4.

Precedence: manual > csv = import > provider. A provider never overwrites a manual, CSV or
imported price; between providers, only a source of higher priority (lower number) of the same
instrument replaces a price. A price that differs by more than 25 % from the last accepted price
before it (or, without one, from the last declared position price) is stored with
`needs_review = 1` and is not used for valuation until accepted (PRE-T3).

Prices are stored unadjusted (SPEC 5.3), so a registered `split` of the instrument moves the scale
of its quotes on its date. The reference is rescaled by the ratio of every split dated between
the reference and the new price: a jump that the factor explains is not a jump (decision 8).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import NotNullable, select
from sqlalchemy.orm import Session

from app.core.types import MovementType, split_proportions
from app.db import models as m
from app.db.models import PriceSourceKind

REVIEW_THRESHOLD = Decimal("0.25")
_RANK = {
    PriceSourceKind.MANUAL: 3,
    PriceSourceKind.CSV: 2,
    PriceSourceKind.IMPORT: 2,
    PriceSourceKind.PROVIDER: 1,
}


class WriteOutcome(StrEnum):
    NEW = "new"
    REPLACED = "replaced"
    KEPT = "kept"
    UNCHANGED = "unchanged"


@dataclass(frozen=True, slots=True)
class WriteResult:
    outcome: WriteOutcome
    needs_review: bool = False


class SplitConflict(ArithmeticError):
    """Splits of one instrument on one day with different proportions lie between two prices.

    The scale of the older price is unknown, so the newer one goes to review (`E_SPLIT_INVALID`
    in the engine for the same event).
    """


# (date, factor from/to, or None when the rows of that day disagree) sorted by date
SplitEvents = list[tuple[date, Decimal | None]]


def split_events(session: Session, instrument_ids: Iterable[int]) -> dict[int, SplitEvents]:
    """The registered splits of each instrument: one per date, however many accounts hold it.

    The factor is the one that turns an old price into the new scale: `split_from / split_to`.
    Rows of the same day with different proportions give a `None` factor (`split_proportions`).
    """
    ids = sorted(set(instrument_ids))
    out: dict[int, SplitEvents] = {i: [] for i in ids}
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        rows = session.execute(
            select(
                m.Movement.instrument_id,
                m.Movement.trade_date,
                m.Movement.split_from,
                m.Movement.split_to,
            )
            .where(m.Movement.type == MovementType.SPLIT, m.Movement.instrument_id.in_(chunk))
            .order_by(m.Movement.instrument_id, m.Movement.trade_date)
        ).all()
        per: dict[int, list[tuple[date, int, int]]] = {}
        for ins_id, day, old, new in rows:
            if ins_id is not None and old and new:
                per.setdefault(ins_id, []).append((day, int(old), int(new)))
        for ins_id, items in per.items():
            for day, ratio in sorted(split_proportions(items).items()):
                out[ins_id].append((day, None if ratio is None else Decimal(ratio[0]) / ratio[1]))
    return out


def adjust_reference(
    reference: Decimal, ref_date: date | None, on: date, events: SplitEvents
) -> Decimal:
    """`reference` (dated `ref_date`) in the scale of `on`. A reference without date is kept.

    Raises `SplitConflict` if a split of conflicting proportions lies between the two dates.
    """
    if ref_date is None or ref_date == on:
        return reference
    low, high = (ref_date, on) if ref_date < on else (on, ref_date)
    factor = Decimal(1)
    for day, f in events:
        if low < day <= high:
            if f is None:
                raise SplitConflict
            factor *= f
    return reference * factor if ref_date < on else reference / factor


def needs_review[**P](
    price: Decimal, reference: Callable[P, Decimal | None], *args: P.args, **kwargs: P.kwargs
) -> bool:
    """`deviates` from `reference(*args)`; a split conflict on the way also needs review."""
    try:
        return deviates(price, reference(*args, **kwargs))
    except SplitConflict:
        return True


def reference_price(session: Session, instrument_id: int, on: date) -> Decimal | None:
    """Last accepted price before `on` (else the last declared one), in the scale of `on`."""
    found = session.execute(
        select(m.Price.price, m.Price.on_date)
        .where(
            m.Price.instrument_id == instrument_id,
            m.Price.on_date < on,
            m.Price.needs_review.is_(False),
        )
        .order_by(m.Price.on_date.desc())
        .limit(1)
    ).first()
    if found is not None:
        ref_price, ref_date = found
    else:
        declared = session.execute(
            select(m.DeclaredPosition.price, NotNullable(m.DeclaredPosition.price_date))
            .where(
                m.DeclaredPosition.instrument_id == instrument_id,
                m.DeclaredPosition.price.is_not(None),
                m.DeclaredPosition.price_date.is_not(None),
                m.DeclaredPosition.price_date <= on,
            )
            .order_by(m.DeclaredPosition.price_date.desc())
            .limit(1)
        ).first()
        if declared is None or declared[0] is None:
            return None
        ref_price, ref_date = declared[0], declared[1]
    events = split_events(session, [instrument_id])[instrument_id]
    return adjust_reference(ref_price, ref_date, on, events)


def nearest_other_price(
    session: Session, instrument_id: int, on: date, provider: str
) -> Decimal | None:
    """The accepted price of another source closest to `on` (before or after), else a declared one.

    Used for the first prices of a new source (SPEC 7.2): its history usually starts before any
    known price, so "the previous price" alone would not check it. The result is in the scale
    of `on` (splits between the two dates are applied).
    """
    best: tuple[int, date, Decimal] | None = None
    for op, order in (
        (m.Price.on_date <= on, m.Price.on_date.desc()),
        (m.Price.on_date > on, m.Price.on_date),
    ):
        row = session.execute(
            select(m.Price.on_date, m.Price.price)
            .where(
                m.Price.instrument_id == instrument_id,
                op,
                m.Price.needs_review.is_(False),
                (m.Price.provider.is_(None)) | (m.Price.provider != provider),
            )
            .order_by(order)
            .limit(1)
        ).first()
        if row is not None:
            dist = abs((row[0] - on).days)
            if best is None or dist < best[0]:
                best = (dist, row[0], row[1])
    events = split_events(session, [instrument_id])[instrument_id]
    if best is not None:
        return adjust_reference(best[2], best[1], on, events)
    return session.execute(
        select(m.DeclaredPosition.price)
        .where(
            m.DeclaredPosition.instrument_id == instrument_id,
            m.DeclaredPosition.price.is_not(None),
        )
        .order_by(m.DeclaredPosition.price_date.desc())
        .limit(1)
    ).scalar_one_or_none()


def deviates(price: Decimal, reference: Decimal | None) -> bool:
    if reference is None or reference <= 0:
        return False
    return abs(price / reference - 1) > REVIEW_THRESHOLD


def source_priority(session: Session, instrument_id: int, provider: str | None) -> int:
    if provider is None:
        return 99
    value = session.execute(
        select(m.InstrumentPriceSource.priority).where(
            m.InstrumentPriceSource.instrument_id == instrument_id,
            m.InstrumentPriceSource.provider == provider,
        )
    ).scalar_one_or_none()
    return 99 if value is None else value


def write_price(
    session: Session,
    instrument: m.Instrument,
    on: date,
    price: Decimal,
    *,
    source: PriceSourceKind,
    provider: str | None = None,
    priority: int | None = None,
    import_batch_id: int | None = None,
    fill_only: bool = False,
    force_review: bool = False,
) -> WriteResult:
    """Apply one price. `fill_only` (fallback sources) never replaces an existing row."""
    existing = session.execute(
        select(m.Price).where(m.Price.instrument_id == instrument.id, m.Price.on_date == on)
    ).scalar_one_or_none()
    review = source != PriceSourceKind.MANUAL and (
        force_review or needs_review(price, reference_price, session, instrument.id, on)
    )
    if existing is None:
        session.add(
            m.Price(
                instrument_id=instrument.id,
                on_date=on,
                price=price,
                currency=instrument.currency,
                source=source,
                provider=provider,
                needs_review=review,
                import_batch_id=import_batch_id,
            )
        )
        session.flush()
        return WriteResult(WriteOutcome.NEW, review)
    if fill_only:
        return WriteResult(WriteOutcome.KEPT)
    old_rank, new_rank = _RANK[existing.source], _RANK[source]
    if new_rank < old_rank:
        return WriteResult(WriteOutcome.KEPT)
    if source == PriceSourceKind.PROVIDER and existing.provider != provider:
        mine = priority if priority is not None else 99
        if mine >= source_priority(session, instrument.id, existing.provider):
            return WriteResult(WriteOutcome.KEPT)
    if (
        existing.price == price
        and existing.source == source
        and existing.provider == provider
        and existing.import_batch_id == import_batch_id
    ):
        return WriteResult(WriteOutcome.UNCHANGED)
    if import_batch_id is not None and existing.import_batch_id != import_batch_id:
        # Keep what the batch replaces: a rollback of the batch puts it back.
        session.add(
            m.PriceReplaced(
                batch_id=import_batch_id,
                instrument_id=instrument.id,
                on_date=on,
                price=existing.price,
                currency=existing.currency,
                source=existing.source,
                provider=existing.provider,
                needs_review=existing.needs_review,
                prev_batch_id=existing.import_batch_id,
                fetched_at=existing.fetched_at,
            )
        )
    existing.price = price
    existing.source = source
    existing.provider = provider
    existing.import_batch_id = import_batch_id
    existing.needs_review = review
    session.flush()
    return WriteResult(WriteOutcome.REPLACED, review)


@dataclass(frozen=True, slots=True)
class PricesRolledBack:
    deleted: int
    restored: int
    first_day: dict[int, date]  # instrument id -> earliest date touched


def rollback_batch_prices(session: Session, batch_id: int) -> PricesRolledBack:
    """Undo the prices of a batch: delete what it wrote and put back what it replaced.

    A replaced price comes back only if nothing else replaced the batch's price since. In any
    order of rollbacks nothing is resurrected: a batch that replaced a price of another batch
    that is already rolled back leaves nothing, and a later batch that replaced this batch's
    price inherits what this batch had replaced (so rolling that one back restores the right
    price). A price replaced by hand (manual edit) is left as it is.
    """
    saved = {
        (r.instrument_id, r.on_date): r
        for r in session.scalars(
            select(m.PriceReplaced).where(m.PriceReplaced.batch_id == batch_id)
        )
    }
    first: dict[int, date] = {}
    deleted = restored = 0
    current = list(session.scalars(select(m.Price).where(m.Price.import_batch_id == batch_id)))
    for row in current:
        key = (row.instrument_id, row.on_date)
        if key[0] not in first or key[1] < first[key[0]]:
            first[key[0]] = key[1]
        session.delete(row)
        deleted += 1
    session.flush()
    for row in current:
        old = saved.pop((row.instrument_id, row.on_date), None)
        if old is None:
            continue
        session.add(
            m.Price(
                instrument_id=old.instrument_id,
                on_date=old.on_date,
                price=old.price,
                currency=old.currency,
                source=old.source,
                provider=old.provider,
                needs_review=old.needs_review,
                import_batch_id=old.prev_batch_id,
                fetched_at=old.fetched_at,
            )
        )
        session.delete(old)
        restored += 1
    # A later batch replaced the price of this one: it now answers for what this batch replaced.
    for later in session.scalars(
        select(m.PriceReplaced).where(m.PriceReplaced.prev_batch_id == batch_id)
    ):
        old = saved.pop((later.instrument_id, later.on_date), None)
        if old is None:  # this batch had added the price: nothing to bring back
            session.delete(later)
            continue
        later.price = old.price
        later.currency = old.currency
        later.source = old.source
        later.provider = old.provider
        later.needs_review = old.needs_review
        later.prev_batch_id = old.prev_batch_id
        later.fetched_at = old.fetched_at
        session.delete(old)
    for old in saved.values():  # the price was replaced by hand since: leave it
        session.delete(old)
    session.flush()
    return PricesRolledBack(deleted, restored, first)
