"""Write and undo an internal match (SPEC 6.6.3 to 6.6.5) inside the transaction of the caller.

Every change revalidates eligibility and relation, keeps what it replaces in
``movement_match.original`` and leaves an audit row with ids, kinds and counts only.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from typing import Final, Literal

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.types import Actor, MovementType
from app.db import models as m
from app.db.audit import AuditAction, write_audit
from app.db.models import MovementOrigin
from app.db.repository import base_currency, first_day
from app.imports.group_store import audit_group
from app.imports.match_original import (
    AbsorbedLine,
    MatchError,
    MatchOriginal,
    MatchOriginalLeg,
    RestatedOp,
)
from app.imports.match_universe import FileRowInfo, StoredLeg, stored_legs, stored_ops
from app.imports.matching import (
    MATCH_MAX_DAYS,
    CashLeg,
    ChargeAction,
    MatchKey,
    MatchKind,
    MatchSideRef,
    relation,
)
from app.imports.types import SourceRef

_CENTS4: Final = Decimal("0.0001")
MT = MovementType


# --------------------------------------------------------------------------- helpers


def _actor_text(actor: Actor) -> str:
    return f"{actor.kind}:{actor.id}" if actor.id else actor.kind


def _touch(touched: dict[int, date] | None, account_id: int | None, day: date) -> None:
    if touched is None or account_id is None:
        return
    if account_id not in touched or day < touched[account_id]:
        touched[account_id] = day


def _movement(session: Session, movement_id: int, code: str) -> m.Movement:
    mv = session.get(m.Movement, movement_id)
    if mv is None:
        raise MatchError(code)
    return mv


def _original_leg(mv: m.Movement) -> MatchOriginalLeg:
    return MatchOriginalLeg(
        id=mv.id,
        type=mv.type,
        category_id=mv.category_id,
        category_source=mv.category_source.value if mv.category_source else None,
        category_rule_id=mv.category_rule_id,
    )


def _file_original_leg(info: FileRowInfo, written_id: int | None) -> MatchOriginalLeg:
    return MatchOriginalLeg(
        id=written_id,
        type=info.type,
        category_id=info.category_id,
        category_source=info.category_source,
        category_rule_id=info.category_rule_id,
    )


def _absorbed_of(mv: m.Movement) -> AbsorbedLine:
    return AbsorbedLine(
        id=mv.id,
        account_id=mv.account_id,
        type=mv.type,
        trade_date=mv.trade_date,
        value_date=mv.value_date,
        seq=mv.seq,
        amount=mv.amount,
        currency=mv.currency,
        amount_base=mv.amount_base,
        fee=mv.fee,
        tax=mv.tax,
        description=mv.description,
        counterparty=mv.counterparty,
        category_id=mv.category_id,
        category_source=mv.category_source.value if mv.category_source else None,
        category_rule_id=mv.category_rule_id,
        external_id=mv.external_id,
        dedupe_key=mv.dedupe_key,
        import_batch_id=mv.import_batch_id,
        origin=_origin(mv.origin),
        note=mv.note,
        extraordinary=mv.extraordinary,
    )


def _origin(origin: MovementOrigin) -> Literal["manual", "profile", "portfolio_performance"]:
    if origin is MovementOrigin.PROFILE:
        return "profile"
    if origin is MovementOrigin.PORTFOLIO_PERFORMANCE:
        return "portfolio_performance"
    return "manual"


def _absorbed_of_file(info: FileRowInfo, batch_id: int | None) -> AbsorbedLine:
    return AbsorbedLine(
        id=None,
        account_id=info.account_id,
        type=info.type,
        trade_date=info.trade_date,
        value_date=info.value_date,
        seq=info.seq,
        amount=info.amount,
        currency=info.currency,
        amount_base=None,
        fee=None,
        tax=None,
        description=info.description,
        counterparty=info.counterparty,
        category_id=info.category_id,
        category_source=info.category_source,
        category_rule_id=info.category_rule_id,
        external_id=info.external_id,
        dedupe_key=info.dedupe_key,
        import_batch_id=batch_id,
        origin="profile",
    )


def _set_category(mv: m.Movement, leg: MatchOriginalLeg, session: Session) -> None:
    """Restore ``type`` and the category of a leg; a category or rule that no longer exists
    becomes NULL (6.6.5)."""
    mv.type = leg.type
    category = leg.category_id
    if category is not None and session.get(m.Category, category) is None:
        category = None
    rule = leg.category_rule_id
    if rule is not None and session.get(m.CategoryRule, rule) is None:
        rule = None
    source = m.CategorySource(leg.category_source) if category and leg.category_source else None
    mv.category_id = category if source is not None else None
    mv.category_source = source
    mv.category_rule_id = rule if source is m.CategorySource.RULE else None


def _restate(op: m.Movement, leg: CashLeg, base: str) -> RestatedOp:
    """The operation becomes what was really paid: the amount and currency of the line, fee and
    tax at the same rate (the price stays in the currency of the instrument)."""
    before = RestatedOp(
        amount=op.amount,
        currency=op.currency,
        amount_base=op.amount_base,
        fee=op.fee,
        tax=op.tax,
    )
    factor = leg.amount / op.amount
    op.amount, op.currency = leg.amount, leg.currency
    op.amount_base = leg.amount if leg.currency == base else None
    if op.fee is not None:
        op.fee = (op.fee * factor).quantize(_CENTS4)
    if op.tax is not None:
        op.tax = (op.tax * factor).quantize(_CENTS4)
    return before


def _audit(
    session: Session,
    action: AuditAction,
    match_id: int,
    *,
    kind: MatchKind,
    charge_action: ChargeAction | None,
    movement_ids: Sequence[int],
    batch_id: int | None,
    origin: Literal["import", "screen"],
    actor: Actor,
) -> None:
    write_audit(
        session.connection(),
        action,
        object_type="movement_match",
        object_id=match_id,
        detail={
            "kind": kind,
            "action": charge_action,
            "movement_ids": list(movement_ids),
            "origin": origin,
            "batch_id": batch_id,
        },
        actor=actor,
    )


# --------------------------------------------------------------------------- guards


def in_group(session: Session, movement_id: int) -> bool:
    """Whether the movement is a leg of an applied securities group (6.8.13)."""
    found = session.scalar(
        select(m.MovementMatchLeg.match_id)
        .where(m.MovementMatchLeg.movement_id == movement_id)
        .limit(1)
    )
    return found is not None


def _guard_deposits(session: Session, ids: Sequence[int]) -> None:
    """``E_MOVEMENT_HAS_DEPOSIT``: a match never changes or absorbs a movement of a deposit."""
    found = session.scalar(
        select(m.Deposit.id)
        .where(or_(m.Deposit.open_movement_id.in_(ids), m.Deposit.close_movement_id.in_(ids)))
        .limit(1)
    )
    if found is not None:
        raise MatchError("E_MOVEMENT_HAS_DEPOSIT")


def guard_movement(session: Session, movement_id: int) -> None:
    """``E_MOVEMENT_HAS_MATCH`` if the movement is in an applied match (6.6.5, «Protección»)."""
    found = session.scalar(
        select(m.MovementMatch.id)
        .where(
            m.MovementMatch.status == m.MatchStatus.APPLIED,
            or_(
                m.MovementMatch.first_id == movement_id,
                m.MovementMatch.second_id == movement_id,
            ),
        )
        .limit(1)
    )
    if found is not None or in_group(session, movement_id):
        raise MatchError("E_MOVEMENT_HAS_MATCH")


# --------------------------------------------------------------------------- apply


def _resolve_stored_leg(session: Session, ref: int, code: str) -> StoredLeg:
    found = stored_legs(session, ids=[ref])
    if not found:
        raise MatchError(code)
    return found[0]


def apply_pair(
    session: Session,
    key: MatchKey,
    *,
    actor: Actor,
    batch_id: int | None,
    expected_action: ChargeAction | None = None,
    file_rows: Mapping[SourceRef, FileRowInfo] | None = None,
    written: Mapping[SourceRef, int] | None = None,
    touched: dict[int, date] | None = None,
    code: str = "E_MATCH_NOT_ELIGIBLE",
    max_days: int = MATCH_MAX_DAYS,
    early_days: int = 0,
) -> int:
    """Convert a pair and record it (6.6.3 and 6.6.4). Returns the id of the ``applied`` row.

    A side that is a ``SourceRef`` is a row of the batch being committed: ``file_rows`` describes
    it and ``written`` gives the id of the movement already written for it (transfers only).
    Everything stored is revalidated here, inside the transaction; a failure is ``code``.
    """
    file_rows = file_rows or {}
    written = written or {}
    origin: Literal["import", "screen"] = "import" if batch_id is not None else "screen"
    if key.kind == "transfer":
        return _apply_transfer(
            session,
            key,
            actor,
            batch_id,
            origin,
            file_rows,
            written,
            touched,
            code,
            max_days,
            early_days,
        )
    return _apply_charge(
        session, key, actor, batch_id, origin, expected_action, file_rows, written, touched, code
    )


def _transfer_side(
    session: Session,
    ref: MatchSideRef,
    file_rows: Mapping[SourceRef, FileRowInfo],
    written: Mapping[SourceRef, int],
    code: str,
) -> tuple[CashLeg, int, MatchOriginalLeg]:
    """(leg, id of its movement, original values) of one side of a transfer."""
    if isinstance(ref, int):
        stored = _resolve_stored_leg(session, ref, code)
        mv = _movement(session, ref, code)
        return stored.leg, ref, _original_leg(mv)
    info = file_rows.get(ref)
    movement_id = written.get(ref)
    if info is None or movement_id is None:
        raise MatchError(code)
    return info.leg(ref), movement_id, _file_original_leg(info, movement_id)


def _apply_transfer(
    session: Session,
    key: MatchKey,
    actor: Actor,
    batch_id: int | None,
    origin: Literal["import", "screen"],
    file_rows: Mapping[SourceRef, FileRowInfo],
    written: Mapping[SourceRef, int],
    touched: dict[int, date] | None,
    code: str,
    max_days: int = MATCH_MAX_DAYS,
    early_days: int = 0,
) -> int:
    out_leg, out_id, out_orig = _transfer_side(session, key.first, file_rows, written, code)
    in_leg, in_id, in_orig = _transfer_side(session, key.second, file_rows, written, code)
    found = relation(out_leg, in_leg, max_days=max_days, early_days=early_days)
    if found is None or found.key.kind != "transfer" or found.key.first != out_leg.ref:
        raise MatchError(code)
    out_mv, in_mv = _movement(session, out_id, code), _movement(session, in_id, code)
    _guard_deposits(session, [out_id, in_id])
    for mv in (out_mv, in_mv):
        mv.category_id = None
        mv.category_source = None
        mv.category_rule_id = None
    out_mv.type, in_mv.type = MT.TRANSFER_OUT, MT.TRANSFER_IN
    session.flush()
    out_mv.transfer_peer_id = in_mv.id
    session.flush()
    in_mv.transfer_peer_id = out_mv.id
    row = _record(
        session,
        kind=m.MatchKind.TRANSFER,
        action=None,
        first_id=out_id,
        second_id=in_id,
        original=MatchOriginal(legs=[out_orig, in_orig]),
        absorbed=None,
        batch_id=batch_id,
        actor=actor,
    )
    day = min(out_mv.trade_date, in_mv.trade_date)
    _touch(touched, out_mv.account_id, day)
    _touch(touched, in_mv.account_id, day)
    _audit(
        session, AuditAction.MATCH_APPLY, row.id, kind="transfer", charge_action=None,
        movement_ids=[out_id, in_id], batch_id=batch_id, origin=origin, actor=actor,
    )  # fmt: skip
    return row.id


def _apply_charge(
    session: Session,
    key: MatchKey,
    actor: Actor,
    batch_id: int | None,
    origin: Literal["import", "screen"],
    expected_action: ChargeAction | None,
    file_rows: Mapping[SourceRef, FileRowInfo],
    written: Mapping[SourceRef, int],
    touched: dict[int, date] | None,
    code: str,
) -> int:
    # the operation is stored, or (0.1.0.dev12) a row of the securities batch being committed,
    # already written; its cash line is then a stored movement
    op_id = key.first if isinstance(key.first, int) else written.get(key.first)
    if op_id is None or (not isinstance(key.first, int) and not isinstance(key.second, int)):
        raise MatchError(code)
    ops = stored_ops(session, ids=[op_id])
    if not ops:
        raise MatchError(code)
    op = ops[0].op
    op_mv = _movement(session, op_id, code)
    line_mv: m.Movement | None = None
    if isinstance(key.second, int):
        leg = _resolve_stored_leg(session, key.second, code).leg
        line_mv = _movement(session, key.second, code)
        absorbed = _absorbed_of(line_mv)
    else:
        info = file_rows.get(key.second)
        if info is None:
            raise MatchError(code)
        leg = info.leg(key.second)
        absorbed = _absorbed_of_file(info, batch_id)
    found = relation(op, leg)
    if found is None or found.action is None:
        raise MatchError(code)
    if expected_action is not None and expected_action != found.action:
        raise MatchError("E_MATCH_STALE")  # the server computes another action than the user saw
    previous_cash = op_mv.cash_account_id
    restated = _restate(op_mv, leg, base_currency(session)) if found.doubtful else None
    original = MatchOriginal(cash_account_id=previous_cash, absorbed=absorbed, restated=restated)
    if found.action == "link":
        op_mv.cash_account_id = leg.account_id
    day = min(op.trade_date, first_day(leg.trade_date, leg.value_date))
    _touch(touched, op.account_id, day)
    _touch(touched, leg.account_id, day)
    movement_ids = [op_id]
    _guard_deposits(session, [op_id] if line_mv is None else [op_id, line_mv.id])
    if line_mv is not None:
        movement_ids.append(line_mv.id)
        session.delete(line_mv)
    session.flush()
    row = _record(
        session,
        kind=m.MatchKind.CHARGE,
        action=m.MatchAction(found.action),
        first_id=op_id,
        second_id=None,
        original=original,
        absorbed=absorbed,
        batch_id=batch_id,
        actor=actor,
    )
    _audit(
        session, AuditAction.MATCH_APPLY, row.id, kind="charge", charge_action=found.action,
        movement_ids=movement_ids, batch_id=batch_id, origin=origin, actor=actor,
    )  # fmt: skip
    return row.id


def _record(
    session: Session,
    *,
    kind: m.MatchKind,
    action: m.MatchAction | None,
    first_id: int,
    second_id: int | None,
    original: MatchOriginal,
    absorbed: AbsorbedLine | None,
    batch_id: int | None,
    actor: Actor,
) -> m.MovementMatch:
    if second_id is not None:  # a dismissal of the same pair is replaced by the acceptance
        for old in session.scalars(
            select(m.MovementMatch).where(
                m.MovementMatch.status == m.MatchStatus.DISMISSED,
                m.MovementMatch.kind == kind,
                m.MovementMatch.first_id == first_id,
                m.MovementMatch.second_id == second_id,
            )
        ):
            session.delete(old)
        session.flush()
    row = m.MovementMatch(
        kind=kind,
        status=m.MatchStatus.APPLIED,
        action=action,
        first_id=first_id,
        second_id=second_id,
        original=original.model_dump_json(),
        absorbed_account_id=None if absorbed is None else absorbed.account_id,
        absorbed_dedupe_key=None if absorbed is None else absorbed.dedupe_key,
        absorbed_batch_id=None if absorbed is None else absorbed.import_batch_id,
        import_batch_id=batch_id,
        created_by=_actor_text(actor),
    )
    session.add(row)
    session.flush()
    return row


def record_dismissal(
    session: Session, key: MatchKey, *, batch_id: int | None, actor: Actor, audit: bool = True
) -> tuple[int, bool]:
    """Store a dismissal of a pair of stored movements. Returns (id, created).

    ``audit=False`` for the dismissal an undo leaves behind: the ``match.undo`` row covers it."""
    if not isinstance(key.first, int) or not isinstance(key.second, int):
        raise MatchError("E_MATCH_NOT_ELIGIBLE")
    kind = m.MatchKind(key.kind)
    existing = session.scalar(
        select(m.MovementMatch.id).where(
            m.MovementMatch.status == m.MatchStatus.DISMISSED,
            m.MovementMatch.kind == kind,
            m.MovementMatch.first_id == key.first,
            m.MovementMatch.second_id == key.second,
        )
    )
    if existing is not None:
        return existing, False
    row = m.MovementMatch(
        kind=kind,
        status=m.MatchStatus.DISMISSED,
        first_id=key.first,
        second_id=key.second,
        import_batch_id=batch_id,
        created_by=_actor_text(actor),
    )
    session.add(row)
    session.flush()
    if audit:
        _audit(
            session, AuditAction.MATCH_DISMISS, row.id, kind=key.kind, charge_action=None,
            movement_ids=[key.first, key.second], batch_id=batch_id,
            origin="import" if batch_id is not None else "screen", actor=actor,
        )  # fmt: skip
    return row.id, True


# --------------------------------------------------------------------------- undo


def _restore_leg(
    session: Session, original: MatchOriginalLeg, current_id: int
) -> m.Movement | None:
    mv = session.get(m.Movement, current_id)
    if mv is None:
        return None
    mv.transfer_peer_id = None
    _set_category(mv, original, session)
    return mv


def _insert_absorbed(session: Session, a: AbsorbedLine) -> int:
    """Insert the absorbed line again (same id if it had one). ``E_MATCH_STALE`` on a clash."""
    if a.id is not None and session.get(m.Movement, a.id) is not None:
        raise MatchError("E_MATCH_STALE")
    if a.dedupe_key is not None and session.scalar(
        select(m.Movement.id).where(
            m.Movement.account_id == a.account_id, m.Movement.dedupe_key == a.dedupe_key
        )
    ):
        raise MatchError("E_MATCH_STALE")
    category = a.category_id if a.category_id and session.get(m.Category, a.category_id) else None
    rule = (
        a.category_rule_id
        if a.category_rule_id and session.get(m.CategoryRule, a.category_rule_id)
        else None
    )
    source = m.CategorySource(a.category_source) if a.category_source and category else None
    mv = m.Movement(
        id=a.id,
        account_id=a.account_id,
        instrument_id=None,
        type=a.type,
        trade_date=a.trade_date,
        value_date=a.value_date,
        seq=a.seq,
        amount=a.amount,
        currency=a.currency,
        amount_base=a.amount_base,
        fee=a.fee,
        tax=a.tax,
        description=a.description,
        counterparty=a.counterparty,
        category_id=category,
        category_source=source,
        category_rule_id=rule if source is m.CategorySource.RULE else None,
        external_id=a.external_id,
        dedupe_key=a.dedupe_key,
        import_batch_id=a.import_batch_id,
        origin=MovementOrigin(a.origin),
        note=a.note,
        extraordinary=a.extraordinary,
    )
    session.add(mv)
    session.flush()
    return mv.id


def _undo_row(
    session: Session,
    row: m.MovementMatch,
    *,
    rollback_of: int | None,
    touched: dict[int, date] | None,
) -> tuple[MatchKey | None, list[int]]:
    """Undo one applied row. ``rollback_of``: the batch being reverted (6.6.5): only what does not
    belong to it is restored and an absorbed line of the file is not inserted again.

    Returns the pair for the dismissal that the screen leaves behind, and the ids involved.
    """
    if row.original is None:  # pragma: no cover - the CHECK ties original to applied rows
        raise MatchError("E_MATCH_NOT_FOUND")
    original = MatchOriginal.model_validate_json(row.original)
    if row.kind is m.MatchKind.SECURITY_TRANSFER:
        return None, _undo_group(session, row, original, rollback_of, touched)
    if row.kind is m.MatchKind.TRANSFER:
        if row.second_id is None:  # pragma: no cover - the CHECK forbids it
            raise MatchError("E_MATCH_NOT_FOUND")
        ids = [row.first_id, row.second_id]
        for leg_original, movement_id in zip(original.legs, ids, strict=True):
            mv = session.get(m.Movement, movement_id)
            if mv is None or (rollback_of is not None and mv.import_batch_id == rollback_of):
                continue  # the batch deletes its own movements
            _restore_leg(session, leg_original, movement_id)
            _touch(touched, mv.account_id, mv.trade_date)
        for movement_id in ids:  # a leg of the batch keeps no pointer to a restored one
            mv = session.get(m.Movement, movement_id)
            if mv is not None:
                mv.transfer_peer_id = None
        session.flush()
        dismissal: MatchKey | None = MatchKey("transfer", ids[0], ids[1])
        return dismissal, ids
    op = session.get(m.Movement, row.first_id)
    ids = [row.first_id]
    if op is not None:
        op.cash_account_id = original.cash_account_id
        if original.restated is not None:
            before = original.restated
            op.amount, op.currency = before.amount, before.currency
            op.amount_base, op.fee, op.tax = before.amount_base, before.fee, before.tax
        _touch(touched, op.account_id, op.trade_date)
        if row.action is m.MatchAction.LINK:
            absorbed = original.absorbed
            if absorbed is not None:
                absorbed_day = first_day(absorbed.trade_date, absorbed.value_date)
                _touch(touched, absorbed.account_id, min(op.trade_date, absorbed_day))
    dismissal = None
    if original.absorbed is not None and (
        rollback_of is None or original.absorbed.import_batch_id != rollback_of
    ):  # a stored line absorbed by an operation of the batch is restored (0.1.0.dev12)
        line_id = _insert_absorbed(session, original.absorbed)
        ids.append(line_id)
        _touch(
            touched,
            original.absorbed.account_id,
            first_day(original.absorbed.trade_date, original.absorbed.value_date),
        )
        dismissal = MatchKey("charge", row.first_id, line_id)
    session.flush()
    return dismissal, ids


def _undo_group(
    session: Session,
    row: m.MovementMatch,
    original: MatchOriginal,
    rollback_of: int | None,
    touched: dict[int, date] | None,
) -> list[int]:
    """Drop the legs of a securities group and give each movement its ``cost_override`` back
    (6.8.13). The legs of the reverted batch are not restored: the batch deletes them."""
    legs = list(
        session.scalars(
            select(m.MovementMatchLeg)
            .where(m.MovementMatchLeg.match_id == row.id)
            .order_by(m.MovementMatchLeg.ordinal)
        )
    )
    ids = [leg.movement_id for leg in legs]
    before = {x.id: x.cost_override for x in original.group}
    for leg in legs:
        mv = session.get(m.Movement, leg.movement_id)
        if mv is not None:
            _touch(touched, mv.account_id, mv.trade_date)
            if rollback_of is None or mv.import_batch_id != rollback_of:
                mv.cost_override = before.get(mv.id)
        session.delete(leg)  # before the movement: the foreign key is RESTRICT
    session.flush()
    return ids


def _group_audit(
    session: Session,
    action: AuditAction,
    row: m.MovementMatch,
    movement_ids: list[int],
    actor: Actor,
) -> None:
    audit_group(session, action, row, movement_ids, "screen", row.import_batch_id, actor)
