"""Internal transfers and investment charges in the import preview (SPEC 6.6.3, step 6c).

Runs after the deduplication (6) and the categorization (6b) of every derivation of the preview
(``Importer._assemble``): the category of a row is a condition of eligibility (6.6.1, 3), also the
one the user changed by hand in the preview. It only **proposes**: the pairs the user accepted are
the only thing that changes the batch (a transfer leg is written as ``transfer_in`` / ``out``
without category; the line of a charge is not written, status ``ignored``); an undecided proposal
changes nothing.

Universe: the rows of the file that are considered (``cash`` rows classified only by the sign) and
the stored movements whose amount, date and eligibility could relate to them, read by canonical
amount text in batches of 500 with at most ``MATCH_LOOKUP_MAX`` rows per query; if any query hits
that limit nothing is proposed (``W_MATCH_TRUNCATED``), because a truncated universe could make a
pair look unique that is not. Nothing here logs a value.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.types import MovementType
from app.db import models as m
from app.imports.assemble import Assembly, BatchState, Item, movement_totals, recount
from app.imports.match_universe import _converter
from app.imports.matches import (
    FileRowInfo,
    MatchError,
    MatchRow,
    MatchSideView,
    StoredLeg,
    StoredOp,
    _views,
    dismissed_pairs,
    stored_legs,
    stored_ops,
)
from app.imports.matching import (
    MATCH_DATE_SLACK,
    MATCH_LOOKUP_MAX,
    MATCH_MAX_DAYS,
    AmbiguousLeg,
    CashLeg,
    ChargeAction,
    InvestmentOp,
    MatchKey,
    MatchProposal,
    MatchSideRef,
    find_matches,
    format_side,
    relation,
)
from app.imports.types import (
    ImportError_,
    ParsedCashLine,
    ParsedMovement,
    PreviewDecisions,
    RowIssue,
    SourceRef,
)

MT = MovementType
MAX_ACCEPT_PER_CALL: Final = 500
MAX_DECISIONS: Final = 5_000  # accepted (and dismissed) pairs kept in a batch
_BATCH: Final = 500
_NOREF: Final = SourceRef(0, 0, None)


@dataclass(frozen=True, slots=True)
class AcceptedMatch:
    key: MatchKey
    action: ChargeAction | None
    days: int


@dataclass(slots=True)
class MatchPlan:
    """What the preview derived for 6.6; ``asm.matches``."""

    proposals: list[MatchProposal] = field(default_factory=list)
    ambiguous: list[AmbiguousLeg] = field(default_factory=list)
    accepted: list[AcceptedMatch] = field(default_factory=list)
    dismissed: list[MatchKey] = field(default_factory=list)
    truncated: bool = False
    considered: dict[SourceRef, Item] = field(default_factory=dict)
    # 0.1.0.dev12: the buys and sells of a securities batch, whose bank charge may be stored
    ops: dict[SourceRef, InvestmentOp] = field(default_factory=dict)
    op_items: dict[SourceRef, Item] = field(default_factory=dict)
    decided: list[MatchProposal] = field(default_factory=list)  # accepted and dismissed pairs


# --------------------------------------------------------------------------- the rows considered


def _considered(session: Session, items: Sequence[Item]) -> dict[SourceRef, Item]:
    """The rows that can take part (6.6.3 and 6.6.1): ``cash`` rows classified by the sign, "ok",
    on an account with its own cash, not archived and without a manual income or expense
    category."""
    rows = [
        it
        for it in items
        if it.status == "ok"
        and it.account_id is not None
        and isinstance(it.parsed, ParsedCashLine)
        and it.parsed.by_sign
        and it.parsed.amount != 0
        and it.parsed.type in (MT.CONTRIBUTION, MT.WITHDRAWAL)
    ]
    if not rows:
        return {}
    accounts = {int(it.account_id or 0) for it in rows}
    usable = set(
        session.scalars(
            select(m.Account.id).where(
                m.Account.id.in_(sorted(accounts)),
                m.Account.cash_tracking.is_(True),
                m.Account.settlement_account_id.is_(None),
                m.Account.archived_at.is_(None),
            )
        )
    )
    manual = {
        it.category.category_id
        for it in rows
        if it.category is not None and it.category.source == "manual" and it.category.category_id
    }
    blocking: set[int] = set()
    if manual:
        blocking = set(
            session.scalars(
                select(m.Category.id).where(
                    m.Category.id.in_(sorted(c for c in manual if c is not None)),
                    m.Category.kind.in_([m.CategoryKindEnum.INCOME, m.CategoryKindEnum.EXPENSE]),
                )
            )
        )
    out: dict[SourceRef, Item] = {}
    for it in rows:
        category = it.category.category_id if it.category is not None else None
        manual_set = it.category is not None and it.category.source == "manual"
        if it.account_id in usable and not (manual_set and category in blocking):
            out[it.ref] = it
    return out


def file_info(it: Item, seq: int) -> FileRowInfo:
    """The row as it would be written without a match (for ``original`` and the absorbed line)."""
    row = it.parsed
    if not isinstance(row, ParsedCashLine):  # pragma: no cover - only cash rows take part
        raise TypeError("cash line")
    category = it.pre_category if it.pre_category is not None else it.category
    return FileRowInfo(
        account_id=int(it.account_id or 0),
        trade_date=row.trade_date,
        value_date=row.value_date,
        amount=row.amount,
        currency=it.currency,
        type=row.type,
        description=row.description,
        counterparty=row.counterparty,
        external_id=row.external_id,
        dedupe_key=it.final_key,
        seq=seq,
        category_id=None if category is None else category.category_id,
        category_source=None if category is None else category.source,
        category_rule_id=None if category is None else category.rule_id,
    )


def _file_leg(it: Item) -> CashLeg:
    row = it.parsed
    if not isinstance(row, ParsedCashLine):  # pragma: no cover
        raise TypeError("cash line")
    return CashLeg(
        it.ref, int(it.account_id or 0), row.trade_date, row.amount, it.currency, row.value_date
    )


def _considered_ops(
    session: Session, items: Sequence[Item]
) -> tuple[dict[SourceRef, InvestmentOp], dict[SourceRef, Item]]:
    """The buys and sells of a securities batch that can take part (0.1.0.dev12), as the
    operation they would be once written (its cash pocket from its account, 6.6.1)."""
    rows = [
        it
        for it in items
        if it.status == "ok"
        and it.account_id is not None
        and isinstance(it.parsed, ParsedMovement)
        and it.parsed.type in (MT.BUY, MT.SELL)
        and it.parsed.instrument is not None
        and it.parsed.amount != 0
    ]
    if not rows:
        return {}, {}
    accounts = {
        r.id: r
        for r in session.execute(
            select(m.Account.id, m.Account.cash_tracking, m.Account.settlement_account_id).where(
                m.Account.id.in_(sorted({int(it.account_id or 0) for it in rows}))
            )
        )
    }
    convert = _converter(session, {it.currency for it in rows})
    ops: dict[SourceRef, InvestmentOp] = {}
    kept: dict[SourceRef, Item] = {}
    for it in rows:
        row = it.parsed
        account = accounts.get(int(it.account_id or 0))
        if account is None or not isinstance(row, ParsedMovement):  # pragma: no cover
            continue
        if account.settlement_account_id is not None:
            pocket: int | None = account.settlement_account_id
        elif account.cash_tracking:
            pocket = account.id
        else:
            pocket = None
        linkable = pocket is None
        ops[it.ref] = InvestmentOp(
            it.ref, account.id, row.trade_date, row.amount, it.currency, pocket, linkable,
            convert(row.amount, it.currency, row.trade_date),
        )  # fmt: skip
        kept[it.ref] = it
    return ops, kept


# --------------------------------------------------------------------------- the stored universe


def _batches(values: Iterable[Decimal]) -> list[list[Decimal]]:
    ordered = sorted(set(values))
    return [ordered[i : i + _BATCH] for i in range(0, len(ordered), _BATCH)]


def _stored_universe(
    session: Session, files: Sequence[CashLeg]
) -> tuple[list[StoredLeg], list[StoredOp], bool]:
    """Eligible stored legs and operations that could relate to the rows of the file (the date
    window and the amounts of 6.6.3), and whether a query reached ``MATCH_LOOKUP_MAX``."""
    margin = timedelta(days=2 * MATCH_MAX_DAYS + MATCH_DATE_SLACK)
    low = min(x.trade_date for x in files) - margin
    high = max(x.trade_date for x in files) + margin
    amounts = {x.amount for x in files}
    both = amounts | {-a for a in amounts}
    legs: list[StoredLeg] = []
    ops: list[StoredOp] = []
    truncated = False
    for chunk in _batches(both):  # MATCH_LOOKUP_MAX is a cap on the rows of all the queries
        room = MATCH_LOOKUP_MAX - len(legs) - len(ops)
        found = stored_legs(session, amounts=chunk, days=(low, high), limit=max(room, 1))
        legs.extend(found)
        if len(found) >= room:
            return legs, ops, True
    for chunk in _batches(amounts):
        room = MATCH_LOOKUP_MAX - len(legs) - len(ops)
        found_ops = stored_ops(session, amounts=chunk, days=(low, high), limit=max(room, 1))
        ops.extend(found_ops)
        if len(found_ops) >= room:
            return legs, ops, True
    # operations in another currency than the file (6.6.1): proposed as doubtful, so running
    # out of room only leaves them out
    currencies = {x.currency for x in files}
    room = MATCH_LOOKUP_MAX - len(legs) - len(ops)
    if room > 0:
        known = {x.op.movement_id for x in ops}
        only = next(iter(currencies)) if len(currencies) == 1 else None
        ops.extend(
            o
            for o in stored_ops(session, days=(low, high), limit=room, not_in=only)
            if o.op.movement_id not in known and any(c in currencies for c, _ in o.op.converted)
        )
    return legs, ops, truncated


def _stored_for_ops(
    session: Session, files: Sequence[InvestmentOp]
) -> tuple[list[StoredLeg], list[StoredOp], bool]:
    """The stored cash lines that could be the charge of the operations of the file, and the
    stored operations that could claim the same lines (so that a doubt stays a doubt)."""
    margin = timedelta(days=MATCH_MAX_DAYS + MATCH_DATE_SLACK)
    low = min(x.trade_date for x in files) - margin
    high = max(x.trade_date for x in files) + margin
    amounts = {x.amount for x in files} | {a for x in files for _c, a in x.converted}
    legs: list[StoredLeg] = []
    ops: list[StoredOp] = []
    for chunk in _batches(amounts):
        room = MATCH_LOOKUP_MAX - len(legs) - len(ops)
        found = stored_legs(session, amounts=chunk, days=(low, high), limit=max(room, 1))
        legs.extend(found)
        if len(found) >= room:
            return legs, ops, True
    line_amounts = {x.leg.amount for x in legs}
    for chunk in _batches(line_amounts):
        room = MATCH_LOOKUP_MAX - len(legs) - len(ops)
        found_ops = stored_ops(session, amounts=chunk, days=(low, high), limit=max(room, 1))
        ops.extend(found_ops)
        if len(found_ops) >= room:
            return legs, ops, True
    return legs, ops, False


# --------------------------------------------------------------------------- sides of a decision


@dataclass(frozen=True, slots=True)
class _Side:
    element: CashLeg | InvestmentOp
    signature: str  # "" for a row of the file


def _sides(
    session: Session,
    refs: Iterable[MatchSideRef],
    considered: dict[SourceRef, Item],
    file_ops: dict[SourceRef, InvestmentOp] | None = None,
) -> dict[MatchSideRef, _Side]:
    """The elements behind the sides of some pairs: rows of the file that are still considered and
    stored movements that are still eligible (a leg or an operation)."""
    out: dict[MatchSideRef, _Side] = {}
    ids: set[int] = set()
    for ref in refs:
        if isinstance(ref, int):
            ids.add(ref)
        elif ref in considered:
            out[ref] = _Side(_file_leg(considered[ref]), "")
        elif file_ops and ref in file_ops:
            out[ref] = _Side(file_ops[ref], "")
    wanted = sorted(ids)
    for i in range(0, len(wanted), _BATCH):
        chunk = wanted[i : i + _BATCH]
        for leg in stored_legs(session, ids=chunk):
            out[leg.leg.ref] = _Side(leg.leg, leg.signature())
        for op in stored_ops(session, ids=chunk):
            out[op.op.movement_id] = _Side(op.op, op.signature())
    return out


def _valid(key: MatchKey, sides: dict[MatchSideRef, _Side]) -> MatchProposal | None:
    """The relation of the pair if both sides exist and they relate as the key says."""
    first, second = sides.get(key.first), sides.get(key.second)
    if first is None or second is None:
        return None
    if key.kind == "charge" and not isinstance(key.first, int) and not isinstance(key.second, int):
        return None  # a charge always has a stored side
    found = relation(first.element, second.element)
    if found is None or found.key != key:
        return None
    return found


def _signature(key: MatchKey, sides: dict[MatchSideRef, _Side]) -> str:
    return "".join(
        sides[ref].signature
        for ref in (key.first, key.second)
        if ref in sides and not isinstance(ref, SourceRef)
    )


# --------------------------------------------------------------------------- the plan


def plan_matches(
    session: Session,
    batch: m.ImportBatch,
    state: BatchState,
    asm: Assembly,
    items: Sequence[Item],
    *,
    strict: bool = False,
) -> MatchPlan:
    """Derive 6.6 for this preview and apply the accepted pairs to the items.

    ``strict`` (the commit): an accepted pair that is no longer valid (a stored movement changed
    since the user accepted it, or a row stopped being eligible) is ``E_MATCH_STALE`` and nothing
    is written. In a preview such a pair is just dropped and the preview shows the new state.
    """
    plan = MatchPlan()
    asm.matches = plan
    if batch.kind is m.BatchKind.TRANSACTIONS:
        _plan_ops(session, state, asm, plan, items, strict=strict)
        return plan
    if batch.kind is not m.BatchKind.CASH:
        state.match_accepted = []
        state.match_dismissed = []
        return plan
    plan.considered = _considered(session, items)
    accepted = _validated_accepted(session, state, plan, strict=strict)
    plan.accepted = accepted
    files = [_file_leg(it) for it in plan.considered.values()]
    if files:
        legs_s, ops_s, plan.truncated = _stored_universe(session, files)
        if plan.truncated:
            asm.warnings.append(RowIssue(_NOREF, "W_MATCH_TRUNCATED", None, "warning"))
        else:
            stored_ids = [x.leg.ref for x in legs_s if isinstance(x.leg.ref, int)]
            stored_ids += [x.op.movement_id for x in ops_s if isinstance(x.op.movement_id, int)]
            dismissed = dismissed_pairs(session, stored_ids) | set(state.dismissed_keys())
            taken = {ref for a in accepted for ref in (a.key.first, a.key.second)}
            result = find_matches(
                files + [x.leg for x in legs_s],
                [x.op for x in ops_s],
                dismissed=dismissed,
                taken=taken,
                require_file_side=True,
            )
            plan.proposals = list(result.proposals)
            plan.ambiguous = list(result.ambiguous)
            if result.truncated:  # the pair budget ran out: nothing is proposed
                plan.truncated = True
                asm.warnings.append(RowIssue(_NOREF, "W_MATCH_TRUNCATED", None, "warning"))
    plan.dismissed = list(state.dismissed_keys())
    plan.decided = [MatchProposal(a.key, a.action, a.days) for a in accepted]
    sides = _sides(
        session, [r for k in plan.dismissed for r in (k.first, k.second)], plan.considered
    )
    for dkey in plan.dismissed:
        found = _valid(dkey, sides)
        plan.decided.append(found if found is not None else MatchProposal(dkey, None, 0))
    _convert(asm, state, plan, items)
    return plan


def _plan_ops(
    session: Session,
    state: BatchState,
    asm: Assembly,
    plan: MatchPlan,
    items: Sequence[Item],
    *,
    strict: bool,
) -> None:
    """A securities batch (0.1.0.dev12): the bank charge of a buy or sell of the file that is
    already stored. Accepting it writes nothing in the file: at the commit the stored line is
    absorbed by the new operation, as on the screen «Posibles traspasos»."""
    plan.ops, plan.op_items = _considered_ops(session, items)
    accepted = _validated_accepted(session, state, plan, strict=strict)
    plan.accepted = accepted
    files = list(plan.ops.values())
    if files:
        legs_s, ops_s, plan.truncated = _stored_for_ops(session, files)
        if plan.truncated:
            asm.warnings.append(RowIssue(_NOREF, "W_MATCH_TRUNCATED", None, "warning"))
        else:
            stored_ids = [x.leg.ref for x in legs_s if isinstance(x.leg.ref, int)]
            stored_ids += [x.op.movement_id for x in ops_s if isinstance(x.op.movement_id, int)]
            dismissed = dismissed_pairs(session, stored_ids) | set(state.dismissed_keys())
            taken = {ref for a in accepted for ref in (a.key.first, a.key.second)}
            result = find_matches(
                [x.leg for x in legs_s],
                files + [x.op for x in ops_s],
                dismissed=dismissed,
                taken=taken,
                require_file_side=True,
            )
            plan.proposals = list(result.proposals)
            plan.ambiguous = [leg for leg in result.ambiguous if _has_file_side(leg)]
            if result.truncated:
                plan.truncated = True
                asm.warnings.append(RowIssue(_NOREF, "W_MATCH_TRUNCATED", None, "warning"))
    plan.dismissed = list(state.dismissed_keys())
    plan.decided = [MatchProposal(a.key, a.action, a.days) for a in accepted]
    sides = _sides(session, [r for k in plan.dismissed for r in (k.first, k.second)], {}, plan.ops)
    for dkey in plan.dismissed:
        found = _valid(dkey, sides)
        plan.decided.append(found if found is not None else MatchProposal(dkey, None, 0))


def _has_file_side(leg: AmbiguousLeg) -> bool:
    return any(
        isinstance(c.key.first, SourceRef) or isinstance(c.key.second, SourceRef)
        for c in leg.candidates
    )


def _validated_accepted(
    session: Session, state: BatchState, plan: MatchPlan, *, strict: bool
) -> list[AcceptedMatch]:
    """The accepted pairs of the state that still hold (the others are dropped from the state)."""
    entries = [(parse, sig) for parse, sig in _parsed(state)]
    refs = [ref for key, _sig in entries for ref in (key.first, key.second)]
    sides = _sides(session, refs, plan.considered, plan.ops)
    good: list[AcceptedMatch] = []
    kept: list[list[str]] = []
    used: set[MatchSideRef] = set()
    for key, sig in entries:
        found = _valid(key, sides)
        fits = (
            found is not None
            and _signature(key, sides) == sig
            and key.first not in used
            and key.second not in used
        )
        if not fits or found is None:
            if strict:
                raise MatchError("E_MATCH_STALE")
            continue
        used.update((key.first, key.second))
        good.append(AcceptedMatch(key, found.action, found.days))
        kept.append([key.format(), sig])
    state.match_accepted = kept
    return good


def _parsed(state: BatchState) -> list[tuple[MatchKey, str]]:
    return [
        (key, entry[1])
        for key, entry in zip(state.accepted_keys(), state.match_accepted, strict=True)
    ]


def _convert(asm: Assembly, state: BatchState, plan: MatchPlan, items: Sequence[Item]) -> None:
    """Apply the accepted pairs to the rows of the file: converted legs, absorbed lines."""
    changed = False
    for pair in plan.accepted:
        key = pair.key
        for ref in (key.first, key.second):
            it = plan.considered.get(ref) if isinstance(ref, SourceRef) else None
            if it is None:
                continue
            changed = True
            it.pre_category = it.category
            it.category = None
            if key.kind == "charge":
                it.status = "ignored"
                it.absorbed = True
            else:
                it.converted_type = MT.TRANSFER_OUT if ref == key.first else MT.TRANSFER_IN
    if changed:
        asm.totals = {}
        movement_totals(
            asm,
            [it for it in items if it.status == "ok" and isinstance(it.parsed, ParsedCashLine)],
        )
        recount(asm, state)


# --------------------------------------------------------------------------- the user's decisions


def apply_decisions(
    session: Session, state: BatchState, asm: Assembly, d: PreviewDecisions
) -> None:
    """Store accept / dismiss / revoke decisions of 6.6.3 in the state (``asm`` is the current
    assembly, with the plan the user was looking at). Raises ``E_MATCH_NOT_ELIGIBLE`` for a pair
    that is not valid now and ``E_RANGE`` for too many decisions."""
    plan: MatchPlan | None = asm.matches
    if plan is None:  # pragma: no cover - set by every derivation
        raise ImportError_("E_BATCH_STATE")
    if len(d.accept_matches) > MAX_ACCEPT_PER_CALL or len(d.dismiss_matches) > MAX_DECISIONS:
        raise ImportError_("E_RANGE", "accept_matches")
    for key in d.revoke_matches:
        text = key.format()
        state.match_accepted = [e for e in state.match_accepted if e[0] != text]
        state.match_dismissed = [t for t in state.match_dismissed if t != text]
    wanted = list(d.accept_matches)
    if d.accept_all_matches:
        if len(plan.proposals) > MAX_ACCEPT_PER_CALL:
            raise ImportError_("E_RANGE", "accept_all_matches")
        wanted.extend(p.key for p in plan.proposals)
    refs = [ref for k in (*wanted, *d.dismiss_matches) for ref in (k.first, k.second)]
    sides = _sides(session, refs, plan.considered, plan.ops)
    used = {ref for e in state.accepted_keys() for ref in (e.first, e.second)}
    for key in d.dismiss_matches:
        if _valid(key, sides) is None:
            raise MatchError("E_MATCH_NOT_ELIGIBLE")
        text = key.format()
        state.match_accepted = [e for e in state.match_accepted if e[0] != text]
        if text not in state.match_dismissed:
            state.match_dismissed.append(text)
    for key in wanted:
        if not isinstance(key.first, SourceRef) and not isinstance(key.second, SourceRef):
            raise MatchError("E_MATCH_NOT_ELIGIBLE")  # a pair of stored movements: the screen
        if _valid(key, sides) is None or key.first in used or key.second in used:
            raise MatchError("E_MATCH_NOT_ELIGIBLE")
        text = key.format()
        used.update((key.first, key.second))
        state.match_dismissed = [t for t in state.match_dismissed if t != text]
        state.match_accepted.append([text, _signature(key, sides)])
    if len(state.match_accepted) > MAX_DECISIONS or len(state.match_dismissed) > MAX_DECISIONS:
        raise ImportError_("E_RANGE", "accept_matches")


def describe(key: MatchKey) -> str:
    """Compact text of a pair (ids and rows only), for logs and errors."""
    return f"{key.kind} {format_side(key.first)} {format_side(key.second)}"


# --------------------------------------------------------------------------- rows for the screen


@dataclass(frozen=True, slots=True)
class MatchPreviewRows:
    """The pairs of a preview with both sides described, for the section "Traspasos y cargos
    internos" (6.6.3). ``ambiguous`` is grouped by leg, one list of candidates each."""

    proposals: Sequence[MatchRow]
    ambiguous: Sequence[Sequence[MatchRow]]
    accepted: Sequence[MatchRow]
    dismissed: Sequence[MatchRow]


def _file_view(it: Item) -> MatchSideView:
    row = it.parsed
    if not isinstance(row, ParsedCashLine):  # pragma: no cover
        raise TypeError("cash line")
    category = it.pre_category if it.pre_category is not None else it.category
    return MatchSideView(
        None, it.ref, int(it.account_id or 0), row.trade_date, row.type, row.amount, it.currency,
        row.description, None, None if category is None else category.category_id,
    )  # fmt: skip


def _file_op_view(it: Item) -> MatchSideView:
    row = it.parsed
    if not isinstance(row, ParsedMovement):  # pragma: no cover
        raise TypeError("operation")
    return MatchSideView(
        None, it.ref, int(it.account_id or 0), row.trade_date, row.type, row.amount, it.currency,
        row.description, it.instrument_id, None, row.units,
    )  # fmt: skip


def describe_rows(session: Session, plan: MatchPlan) -> MatchPreviewRows:
    """Describe every pair of the plan (rows of the file from the items, stored movements from the
    database). Only the administrator who is importing sees these texts."""
    entries: list[tuple[str, MatchKey, ChargeAction | None, int]] = []
    entries += [("p", p.key, p.action, p.days) for p in plan.proposals]
    entries += [("g", c.key, c.action, c.days) for leg in plan.ambiguous for c in leg.candidates]
    entries += [("a", a.key, a.action, a.days) for a in plan.accepted]
    entries += [("d", k, None, 0) for k in plan.dismissed]
    stored = {
        ref
        for _kind, key, _action, _days in entries
        for ref in (key.first, key.second)
        if isinstance(ref, int)
    }
    views = _views(session, stored)

    def view(ref: MatchSideRef) -> MatchSideView | None:
        if isinstance(ref, int):
            return views.get(ref)
        found = plan.considered.get(ref)
        if found is None:
            op_item = plan.op_items.get(ref)
            return None if op_item is None else _file_op_view(op_item)
        return _file_view(found)

    def row(key: MatchKey, action: ChargeAction | None, days: int) -> MatchRow | None:
        first, second = view(key.first), view(key.second)
        if first is None or second is None:
            return None
        gap = abs((second.trade_date - first.trade_date).days)
        return MatchRow(key, action, gap if days == 0 else days, first, second)

    def rows(tag: str) -> list[MatchRow]:
        made = (row(k, a, d) for t, k, a, d in entries if t == tag)
        return [r for r in made if r is not None]

    grouped: list[list[MatchRow]] = []
    for leg in plan.ambiguous:
        built = (row(c.key, c.action, c.days) for c in leg.candidates)
        group = [r for r in built if r is not None]
        if group:
            grouped.append(group)
    return MatchPreviewRows(rows("p"), grouped, rows("a"), rows("d"))
