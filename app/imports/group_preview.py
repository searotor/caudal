"""Securities transfers in the import preview (SPEC 6.8.8).

Runs in every derivation of the preview of a ``transactions`` file, after the rows are assembled.
It only **proposes**; what the user accepted is the only thing written at commit: a pair as
``transfer_peer_id``, a group of two or more legs as ``movement_match`` (``security_transfer``).

Universe: the eligible securities rows of the file (their position is their row order) and the
eligible stored legs within twice the window around them; with ``MAX_PAIR_LOOKUP`` stored legs, or
more than ``MAX_GROUP_FILE_LEGS`` rows of the file, nothing is proposed (``W_MATCH_TRUNCATED``).
Nothing here logs a value.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.types import MovementType
from app.db import models as m
from app.imports.assemble import MAX_PAIR_LOOKUP, Assembly, BatchState, Item, PairSide
from app.imports.group_store import (
    GroupLegView,
    Valuer,
    Window,
    dismissed_group_keys,
    leg_signature,
    stored_group_legs,
)
from app.imports.matches import MatchError
from app.imports.matching import MatchSideRef
from app.imports.transfer_groups import (
    GROUP_DEFAULT_DAYS,
    GROUP_DEFAULT_TOLERANCE_PCT,
    GROUP_MAX_DAYS,
    QUALITY_RANK,
    AmbiguousSingle,
    GroupKey,
    GroupProposal,
    SecurityLeg,
    ValueSource,
    candidates_for,
    find_transfer_groups,
    group_relation,
    parse_group_key,
)
from app.imports.types import (
    ImportError_,
    ParsedMovement,
    PreviewDecisions,
    RowIssue,
    SourceRef,
)

MT = MovementType
MAX_DECISIONS_PER_CALL: Final = 100  # accept / dismiss / revoke / ack groups (6.8.8)
MAX_ACCEPT_ALL: Final = 500
MAX_STORED_DECISIONS: Final = 5_000
# securities rows of a file that are searched for groups; with more, nothing is proposed
MAX_GROUP_FILE_LEGS: Final = MAX_PAIR_LOOKUP
_NOREF: Final = SourceRef(0, 0, None)


@dataclass(frozen=True, slots=True)
class AcceptedGroup:
    group: GroupProposal
    sources: tuple[ValueSource, ...]  # of the single leg, then of the multiple side


@dataclass(slots=True)
class GroupPlan:
    """What the preview derived for 6.8; ``asm.groups``."""

    proposals: list[GroupProposal] = field(default_factory=list)
    ambiguous: list[AmbiguousSingle] = field(default_factory=list)
    accepted: list[AcceptedGroup] = field(default_factory=list)
    dismissed: list[GroupProposal] = field(default_factory=list)
    truncated: bool = False
    without_value: int = 0  # securities rows that cannot take part for lack of a value
    legs: dict[MatchSideRef, SecurityLeg] = field(default_factory=dict)  # every leg seen
    signatures: dict[MatchSideRef, str] = field(default_factory=dict)
    items: dict[SourceRef, Item] = field(default_factory=dict)  # the rows of the file
    descriptions: dict[int, str | None] = field(default_factory=dict)  # of the stored legs
    taken: set[MatchSideRef] = field(default_factory=set)
    base_currency: str = ""


def _window(state: BatchState) -> Window:
    return (
        int(state.opts.get("max_days", GROUP_DEFAULT_DAYS)),
        Decimal(str(state.opts.get("tolerance", GROUP_DEFAULT_TOLERANCE_PCT))),
    )


def _file_legs(
    session: Session,
    plan: GroupPlan,
    items: Sequence[Item],
    valuer: Valuer,
    window: Window,
) -> list[SecurityLeg]:
    rows: list[tuple[int, Item, ParsedMovement]] = []
    position: dict[int, int] = {}
    for it in items:  # in file order; every row counts for the positions, eligible or not
        position[it.sheet] = position.get(it.sheet, 0) + 1
        row = it.parsed
        if (
            it.status == "ok"
            and it.account_id is not None
            and isinstance(row, ParsedMovement)
            and row.instrument is not None
            and row.type in (MT.TRANSFER_IN, MT.TRANSFER_OUT)
            and row.units
            and (row.units < 0) == (row.type is MT.TRANSFER_OUT)
        ):
            rows.append((position[it.sheet], it, row))
    if not rows:
        return []
    institutions = dict(
        session.execute(
            select(m.Account.id, m.Account.institution_id).where(
                m.Account.id.in_(sorted({int(it.account_id or 0) for _p, it, _r in rows})),
                m.Account.archived_at.is_(None),
            )
        )
        .tuples()
        .all()
    )
    legs: list[SecurityLeg] = []
    for place, it, row in rows:
        account = int(it.account_id or 0)
        if account not in institutions or row.units is None:
            continue
        found = valuer.value(
            declared=row.transfer_value,
            units=row.units,
            price=row.price,
            currency=it.currency,
            instrument_id=it.instrument_id,
            on=row.trade_date,
        )
        if found is None:
            plan.without_value += 1
            continue
        value, source, currency = found
        leg = SecurityLeg(
            ref=it.ref,
            out=row.type is MT.TRANSFER_OUT,
            account_id=account,
            institution_id=institutions[account],
            instrument_id=it.instrument_id,
            trade_date=row.trade_date,
            units=row.units,
            value=value,
            value_source=source,
            currency=currency,
            value_base=valuer.to_base(value, currency, row.trade_date),
            order=(0, it.sheet, place),
            max_days=window[0],
            tolerance_pct=window[1],
        )
        legs.append(leg)
        plan.legs[it.ref] = leg
        plan.signatures[it.ref] = leg_signature(leg, with_instrument=False)
        plan.items[it.ref] = it
    return legs


def _add_stored(
    session: Session,
    plan: GroupPlan,
    valuer: Valuer,
    window: Window,
    *,
    ids: set[int] | None = None,
    days: tuple[date, date] | None = None,
    limit: int | None = None,
) -> bool:
    """Add the stored legs to the plan; True if the query reached ``limit``."""
    found, full = stored_group_legs(
        session, valuer=valuer, ids=ids, days=days, limit=limit, window=window
    )
    for stored in found:
        plan.legs[stored.leg.ref] = stored.leg
        plan.signatures[stored.leg.ref] = stored.signature
        if isinstance(stored.leg.ref, int):
            plan.descriptions[stored.leg.ref] = stored.description
    return full


def _refs(key: GroupKey) -> tuple[MatchSideRef, ...]:
    return (key.single, *key.many)


def _relation(plan: GroupPlan, key: GroupKey, *, manual: bool) -> GroupProposal | str:
    legs = [plan.legs.get(r) for r in _refs(key)]
    found = [x for x in legs if x is not None]
    if len(found) != len(legs):
        return "E_MATCH_NOT_ELIGIBLE"
    result = group_relation(found[0], found[1:], manual=manual, base_currency=plan.base_currency)
    if not isinstance(result, str) and result.key.shape != key.shape:
        return "E_GROUP_INVALID"
    return result


def _sources(plan: GroupPlan, group: GroupProposal) -> tuple[ValueSource, ...]:
    return tuple(plan.legs[r].value_source for r in _refs(group.key))


def _signature(plan: GroupPlan, key: GroupKey) -> str:
    return ".".join(plan.signatures[r] for r in _refs(key))


def plan_groups(
    session: Session,
    batch: m.ImportBatch,
    state: BatchState,
    asm: Assembly,
    items: Sequence[Item],
    *,
    strict: bool = False,
) -> GroupPlan:
    """Derive 6.8 for this preview. ``strict`` (the commit): an accepted group that is no longer
    the same is ``E_MATCH_STALE`` and nothing is written; in a preview it is just dropped."""
    plan = GroupPlan()
    asm.groups = plan
    if batch.kind is not m.BatchKind.TRANSACTIONS:
        state.group_accepted, state.group_dismissed = [], []
        return plan
    valuer = Valuer(session)
    plan.base_currency = valuer.base
    window = _window(state)
    files = _file_legs(session, plan, items, valuer, window)
    accepted_keys = [(parse_group_key(e[0]), e[1], e[2]) for e in state.group_accepted]
    dismissed = [(parse_group_key(e[0]), e[1]) for e in state.group_dismissed]
    decided_ids = {
        r
        for key in [k for k, _s, _q in accepted_keys] + [k for k, _q in dismissed]
        for r in _refs(key)
        if isinstance(r, int)
    }
    universe_full = len(files) > MAX_GROUP_FILE_LEGS
    if files and not universe_full:
        margin = timedelta(days=2 * min(window[0], GROUP_MAX_DAYS))
        days = (
            min(x.trade_date for x in files) - margin,
            max(x.trade_date for x in files) + margin,
        )
        universe_full = _add_stored(session, plan, valuer, window, days=days, limit=MAX_PAIR_LOOKUP)
    universe = [] if universe_full else list(plan.legs.values())
    if decided_ids:  # a decision may reach further than the universe (composed by hand)
        _add_stored(session, plan, valuer, window, ids=decided_ids)
    # legs already paired by a decision of ``state.pairs``
    used: set[MatchSideRef] = {_leg_ref(side) for pair in asm.accepted for side in pair}
    kept: list[list[str]] = []
    for key, signature, quality in accepted_keys:
        found = _relation(plan, key, manual=quality == "manual")
        if (
            isinstance(found, str)
            or any(r in used for r in _refs(key))
            or _signature(plan, key) != signature
            or QUALITY_RANK[found.quality] > QUALITY_RANK[quality]
        ):
            if strict:
                raise MatchError("E_MATCH_STALE")
            continue
        used.update(_refs(key))
        plan.accepted.append(AcceptedGroup(found, _sources(plan, found)))
        kept.append([key.format(), signature, quality])
    state.group_accepted = kept
    plan.taken = used
    for key, quality in dismissed:
        found = _relation(plan, key, manual=quality == "manual")
        if not isinstance(found, str):
            plan.dismissed.append(found)
    if not files:
        return plan
    if universe_full:
        plan.truncated = True
    else:
        stored = [r for r in plan.legs if isinstance(r, int)]
        result = find_transfer_groups(
            universe,
            dismissed=dismissed_group_keys(session, stored),
            dismissed_keys=frozenset(k for k, _q in dismissed),
            taken=used,
            require_file_side=True,
            base_currency=valuer.base,
        )
        plan.proposals = list(result.proposals)
        plan.ambiguous = list(result.ambiguous)
        plan.truncated = result.truncated
        asm.warnings.extend(
            RowIssue(
                a.single if isinstance(a.single, SourceRef) else _NOREF,
                "W_GROUP_SEARCH_LIMITED",
                None,
                "warning",
            )
            for a in result.ambiguous
            if a.limited
        )
    if plan.truncated:
        asm.warnings.append(RowIssue(_NOREF, "W_MATCH_TRUNCATED", None, "warning"))
    return plan


def _leg_ref(side: PairSide) -> MatchSideRef:
    return side if isinstance(side, int) else SourceRef(side.sheet, side.row, None)


# --------------------------------------------------------------------------- decisions


def has_group_decisions(d: PreviewDecisions) -> bool:
    return bool(d.accept_group or d.dismiss_group or d.revoke_group or d.accept_all_matches)


def apply_group_decisions(
    session: Session, state: BatchState, asm: Assembly, d: PreviewDecisions
) -> None:
    """Store accept / dismiss / revoke of groups (``asm``: the assembly the user was looking at).

    Errors: ``E_RANGE`` (too many), ``E_MATCH_NOT_ELIGIBLE``, ``E_GROUP_INVALID``,
    ``E_GROUP_MISMATCH`` and ``E_GROUP_NEEDS_ACK`` (a doubtful group without ``ack_group``).
    """
    plan: GroupPlan | None = asm.groups
    if plan is None:  # pragma: no cover - set by every derivation
        raise ImportError_("E_BATCH_STATE")
    for name in ("accept_group", "dismiss_group", "revoke_group", "ack_group", "composed_group"):
        if len(getattr(d, name)) > MAX_DECISIONS_PER_CALL:
            raise ImportError_("E_RANGE", name)
    for key in d.revoke_group:
        _forget(state, key)
    if not (d.accept_group or d.dismiss_group or d.accept_all_matches):
        return
    valuer = Valuer(session)
    named = {
        r
        for key in (*d.accept_group, *d.dismiss_group)
        for r in _refs(key)
        if isinstance(r, int) and r not in plan.legs
    }
    if named:
        _add_stored(session, plan, valuer, _window(state), ids=named)
    shown = {
        g.key.identity(): g
        for g in [*plan.proposals, *(o for a in plan.ambiguous for o in a.options)]
    }
    for key in d.dismiss_group:
        group = shown.get(key.identity()) or _relation(plan, key, manual=False)
        if isinstance(group, str):
            group = _relation(plan, key, manual=True)
        if isinstance(group, str) or not _touches_file(group.key):
            raise MatchError("E_MATCH_NOT_ELIGIBLE")
        _forget(state, key)
        state.group_dismissed.append([group.key.format(), group.quality])
    wanted: list[GroupProposal] = []
    acked = {key.identity() for key in d.ack_group}
    composed = {key.identity() for key in d.composed_group}
    used = set(plan.taken)
    for entry in state.group_accepted:  # decisions of this same call may have revoked some
        used.update(_refs(parse_group_key(entry[0])))
    for key in d.revoke_group:
        used.difference_update(_refs(key))
    for key in d.accept_group:
        found = None if key.identity() in composed else shown.get(key.identity())
        if found is None:  # composed by hand (6.8.8): ``manual`` unless exact
            made = _relation(plan, key, manual=True)
            if isinstance(made, str):
                raise MatchError(made)
            found = made
        if not _touches_file(found.key) or any(r in used for r in _refs(found.key)):
            raise MatchError("E_MATCH_NOT_ELIGIBLE")
        if found.doubtful and key.identity() not in acked:
            raise ImportError_("E_GROUP_NEEDS_ACK")
        used.update(_refs(found.key))
        wanted.append(found)
    if d.accept_all_matches:  # the normal proposals, never the doubtful ones
        normal = [
            g for g in plan.proposals if not g.doubtful and not any(r in used for r in _refs(g.key))
        ]
        if len(normal) > MAX_ACCEPT_ALL:
            raise ImportError_("E_RANGE", "accept_all_matches")
        wanted.extend(normal)
    for group in wanted:
        _forget(state, group.key)
        state.group_accepted.append(
            [group.key.format(), _signature(plan, group.key), group.quality]
        )
    if max(len(state.group_accepted), len(state.group_dismissed)) > MAX_STORED_DECISIONS:
        raise ImportError_("E_RANGE", "accept_group")


def _forget(state: BatchState, key: GroupKey) -> None:
    identity = key.identity()
    state.group_accepted = [
        e for e in state.group_accepted if parse_group_key(e[0]).identity() != identity
    ]
    state.group_dismissed = [
        e for e in state.group_dismissed if parse_group_key(e[0]).identity() != identity
    ]


def _touches_file(key: GroupKey) -> bool:
    """A group of stored movements only is for the screen."""
    return any(isinstance(r, SourceRef) for r in _refs(key))


# --------------------------------------------------------------------------- for the screen


@dataclass(frozen=True, slots=True)
class GroupView:
    group: GroupProposal
    single: GroupLegView
    many: tuple[GroupLegView, ...]


@dataclass(frozen=True, slots=True)
class AmbiguousView:
    single: GroupLegView
    options: tuple[GroupView, ...]
    limited: bool


@dataclass(frozen=True, slots=True)
class GroupPreviewRows:
    proposals: tuple[GroupView, ...]
    ambiguous: tuple[AmbiguousView, ...]
    accepted: tuple[GroupView, ...]
    dismissed: tuple[GroupView, ...]


def _leg_view(plan: GroupPlan, ref: MatchSideRef) -> GroupLegView:
    leg = plan.legs[ref]
    label: str | None = None
    description: str | None = None
    if isinstance(ref, SourceRef):
        row = plan.items[ref].parsed
        if isinstance(row, ParsedMovement):
            key = row.instrument
            if key is not None:
                label = key.name or key.isin or key.ticker or key.other_code
            description = row.description
    else:
        description = plan.descriptions.get(ref)
    return GroupLegView(
        None if isinstance(ref, SourceRef) else ref,
        ref if isinstance(ref, SourceRef) else None,
        leg.account_id,
        leg.instrument_id,
        label,
        leg.trade_date,
        MT.TRANSFER_OUT if leg.out else MT.TRANSFER_IN,
        leg.units,
        leg.value,
        leg.value_source,
        leg.currency,
        description,
    )


def _view(plan: GroupPlan, group: GroupProposal) -> GroupView:
    return GroupView(
        group,
        _leg_view(plan, group.key.single),
        tuple(_leg_view(plan, r) for r in group.key.many),
    )


def describe_groups(plan: GroupPlan) -> GroupPreviewRows:
    """Every group of the plan with its legs described (only for the importing administrator)."""
    return GroupPreviewRows(
        tuple(_view(plan, g) for g in plan.proposals),
        tuple(
            AmbiguousView(
                _leg_view(plan, a.single),
                tuple(_view(plan, g) for g in a.options),
                a.limited,
            )
            for a in plan.ambiguous
        ),
        tuple(_view(plan, a.group) for a in plan.accepted),
        tuple(_view(plan, g) for g in plan.dismissed),
    )


def compose_options(
    session: Session, state: BatchState, asm: Assembly, single: MatchSideRef
) -> tuple[GroupLegView, tuple[GroupLegView, ...]]:
    """«Componer a mano»: the single leg and the candidates within 31 days (6.8.8)."""
    plan: GroupPlan | None = asm.groups
    if plan is None:  # pragma: no cover
        raise ImportError_("E_BATCH_STATE")
    valuer = Valuer(session)
    window = _window(state)
    if isinstance(single, int) and single not in plan.legs:
        _add_stored(session, plan, valuer, window, ids={single})
    leg = plan.legs.get(single)
    if leg is None or single in plan.taken:
        raise MatchError("E_MATCH_NOT_ELIGIBLE")
    margin = timedelta(days=GROUP_MAX_DAYS)
    days = (leg.trade_date - margin, leg.trade_date + margin)
    _add_stored(session, plan, valuer, window, days=days, limit=MAX_PAIR_LOOKUP)
    others = [x for x in plan.legs.values() if x.ref not in plan.taken]
    found = candidates_for(leg, others)
    return _leg_view(plan, single), tuple(_leg_view(plan, c.ref) for c in found)
