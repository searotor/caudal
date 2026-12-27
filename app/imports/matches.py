"""Internal transfers and investment charges: apply, undo, dismiss, restore, scan (SPEC 6.6, 8.2).

``MatchService`` is the stored side of 6.6: the screen "Posibles traspasos" (``page``, ``apply``,
``dismiss``, ``undo``, ``restore``) and the pieces the import service uses inside its own
transaction (``apply_in``, ``dismiss_in``, ``undo_for_rollback``, ``tombstones``) and the manual
entry (``guard``). The detector itself is the pure ``find_matches`` of ``app.imports.matching``;
here are the queries that build its universe (the eligible legs and operations of 6.6.1), the
changes it makes (always reversible: ``movement_match.original``) and the audit rows.

Nothing here decides on its own: every change starts from an explicit action of an administrator,
revalidates eligibility and relation inside the write transaction (``factory.begin()`` is a
``BEGIN IMMEDIATE``) and leaves ``movement_match`` and ``audit_log`` rows (``match.*``: ids, kinds
and counts, never amounts, descriptions, counterparties or categories). Logs carry no values.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Collection, Mapping, Sequence
from collections.abc import Set as AbstractSet
from contextlib import closing, nullcontext
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Final, Literal, cast

from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.roles import require_admin, require_viewer
from app.core.types import Actor, Money, MovementType
from app.db import models as m
from app.db.audit import AuditAction, acting_as
from app.db.repository import (
    SqlLedgerRepository,
    cache_generation,
)
from app.imports.group_screen import (
    AmbiguousGroup,
    GroupRow,
    GroupScan,
    GroupUniverse,
    apply_group_in,
    compose,
    dismiss_group_in,
    stored_rows,
)
from app.imports.group_store import GroupLegView
from app.imports.match_original import (
    AbsorbedLine,
    MatchError,
    MatchOriginal,
    MatchOriginalLeg,
)
from app.imports.match_store import (
    _actor_text,
    _audit,
    _group_audit,
    _undo_row,
    apply_pair,
    guard_movement,
    in_group,
    record_dismissal,
)
from app.imports.match_universe import (
    FileRowInfo,
    StoredLeg,
    StoredOp,
    Universe,
    _chunks,
    _kind,
    dismissed_pairs,
    stored_legs,
    stored_ops,
    tombstone_set,
)
from app.imports.matching import (
    AMBIGUOUS_SHOWN,
    MATCH_DATE_SLACK,
    MATCH_LOOKUP_MAX,
    MATCH_MAX_DAYS,
    SCAN_MAX,
    SCAN_MAX_SPAN_DAYS,
    AmbiguousLeg,
    ChargeAction,
    MatchKey,
    MatchProposal,
    MatchResult,
    MatchSideRef,
    find_matches,
    format_side,
    relation,
)
from app.imports.rules import MATCH_EARLY_DAYS, MAX_PAIR_DAYS, PairLeg, pairing_error
from app.imports.transfer_groups import GroupKey
from app.imports.types import ImportError_, SourceRef
from app.logging import log_event
from app.prices.settings import local_today_factory

_log = logging.getLogger("caudal.imports")

PAGE_SIZE: Final = 50
BULK_MAX: Final = 500  # proposals accepted, or matches undone, in one bulk call
PENDING_MAX_DAYS: Final = 1096  # the window of `pending` after an import (about three years)
_CHUNK: Final = 500
_ZERO: Final = Decimal(0)
_CENTS4: Final = Decimal("0.0001")
SECTIONS: Final = ("proposals", "ambiguous", "applied", "dismissed")
MT = MovementType
PageKind = Literal["all", "transfer", "charge", "security"]
_PAGE_KINDS: Final = ("all", "transfer", "charge", "security")


# --------------------------------------------------------------------------- views


@dataclass(frozen=True, slots=True)
class MatchSideView:
    """For screens: one leg or the operation. ``ref`` is set for a row of an import preview."""

    movement_id: int | None
    ref: SourceRef | None
    account_id: int
    trade_date: date
    type: MovementType
    amount: Money
    currency: str
    description: str | None
    instrument_id: int | None
    category_id: int | None
    units: Decimal | None = None  # of an operation: tells apart two equal buys of one fund


@dataclass(frozen=True, slots=True)
class MatchRow:
    key: MatchKey
    action: ChargeAction | None
    days: int
    first: MatchSideView
    second: MatchSideView
    match_id: int | None = None
    created_at: str | None = None
    origin: Literal["import", "screen"] | None = None
    leg: str | None = None  # in Ambiguous: the leg (``m<id>``) whose candidate this row is


@dataclass(frozen=True, slots=True)
class PendingCounts:
    safe: int
    doubtful: int
    ambiguous: int
    truncated: bool = False


@dataclass(frozen=True, slots=True)
class PendingItem:
    """One undecided proposal or ambiguous leg: its date and the movements involved."""

    kind: str  # "transfer", "charge" or "security"
    on: date
    movement_ids: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class BulkApplied:
    applied: int
    skipped: int  # marked proposals that were no longer proposed


@dataclass(frozen=True, slots=True)
class OlderWindow:
    """Undecided proposals before the shown window (6.6.4), from the oldest movement on.

    ``count`` is None when that window has too many movements to compute (``truncated``)."""

    start: date
    end: date
    count: int | None


# Widest window of "Posibles traspasos": about 30 years, scanned in pieces of SCAN_MAX_SPAN_DAYS.
SCAN_TOTAL_MAX_DAYS: Final = 15 * SCAN_MAX_SPAN_DAYS
# `older` runs on every visit: cached while nothing changes, and cut after a few seconds (then
# the screen says that there are older proposals without saying how many).
OLDER_CACHE_SECONDS: Final = 600.0
OLDER_CACHE_SIZE: Final = 16
OLDER_MAX_SECONDS: Final = 3.0


def _ledger_version(session: Session) -> tuple[Any, ...]:
    """Changes whenever a movement or a match is added, removed or edited: cheap aggregates and
    the cache generation, which every change of the ledger bumps (`invalidate_cache`)."""
    moves = session.execute(
        select(func.count(), func.max(m.Movement.id)).select_from(m.Movement)
    ).one()
    matches = session.execute(
        select(func.count(), func.max(m.MovementMatch.id)).select_from(m.MovementMatch)
    ).one()
    return (cache_generation(), *moves, *matches)


@dataclass(frozen=True, slots=True)
class MatchPage:
    section: Literal["proposals", "ambiguous", "applied", "dismissed"]
    rows: Sequence[MatchRow]
    page: int
    pages: int
    total: int
    truncated: bool
    # SPEC 6.8: the securities groups of the page; ``ambiguous_groups`` only in that section
    groups: Sequence[GroupRow] = ()
    ambiguous_groups: Sequence[AmbiguousGroup] = ()
    groups_truncated: bool = False  # W_SCAN_TRUNCATED: no securities proposal


def _action(action: m.MatchAction | None) -> ChargeAction | None:
    if action is None:
        return None
    return "ignore" if action is m.MatchAction.IGNORE else "link"


# --------------------------------------------------------------------------- the scan (6.6.4)


@dataclass(frozen=True, slots=True)
class Scan:
    """The stored universe of a window and what ``find_matches`` made of it."""

    result: MatchResult
    truncated: bool
    dates: Mapping[MatchSideRef, date]


_SCAN_MARGIN: Final = timedelta(days=2 * MATCH_MAX_DAYS + MATCH_DATE_SLACK)


def scan(session: Session, start: date, end: date, *, universe: Universe | None = None) -> Scan:
    """Proposals and ambiguous legs among the stored movements of ``[start, end]`` (6.6.4).

    The candidates are looked for in the window widened by ``2 x MATCH_MAX_DAYS``. With more than
    ``SCAN_MAX`` movements nothing is computed (``truncated``). ``universe``: that of a scan in
    pieces, of which this is one.
    """
    if universe is None:
        with closing(Universe(session, start - _SCAN_MARGIN, end + _SCAN_MARGIN)) as own:
            return scan(session, start, end, universe=own)
    found = universe.window(start - _SCAN_MARGIN, end + _SCAN_MARGIN, SCAN_MAX)
    if found is None:
        return Scan(MatchResult((), ()), True, {})
    legs, ops = found
    result = find_matches(
        [x.leg for x in legs], [x.op for x in ops], dismissed=universe.dismissed()
    )
    dates: dict[MatchSideRef, date] = {x.leg.ref: x.leg.trade_date for x in legs}
    dates.update({x.op.movement_id: x.op.trade_date for x in ops})
    return Scan(result, result.truncated, dates)


# --------------------------------------------------------------------------- the service


class MatchService:
    """SPEC 8.2 ``MatchService``. Only an administrator changes anything."""

    def __init__(
        self, factory: sessionmaker[Session], *, today: Callable[[], date] | None = None
    ) -> None:
        self._factory = factory
        self._today = today or local_today_factory(factory)
        # `older` by (kind, before): kept while the movements and the matches do not change.
        self._older: dict[tuple[str, date], tuple[tuple[Any, ...], float, OlderWindow | None]] = {}
        self._older_lock = threading.Lock()

    # ------------------------------------------------------------------ the screen: reading

    def page(
        self,
        actor: Actor,
        *,
        start: date | None,
        end: date | None,
        section: str = "proposals",
        kind: PageKind = "all",
        page: int = 1,
    ) -> MatchPage:
        """A page of one section of "Posibles traspasos" (6.6.4). ``viewer`` or ``admin``."""
        first, last = self._checked(actor, start, end, section, kind, page)
        with self._factory() as session:
            if section in ("applied", "dismissed"):
                return self._stored_page(session, section, kind, page)
            found, securities = self._scans(session, first, last, kind)
            if found.truncated:
                return MatchPage(_section(section), [], 1, 1, 0, True)
            return self._computed_page(session, found, securities, first, last, section, kind, page)

    def page_with_counts(
        self,
        actor: Actor,
        *,
        start: date | None,
        end: date | None,
        section: str = "proposals",
        kind: PageKind = "all",
        page: int = 1,
    ) -> tuple[MatchPage, dict[str, int | None]]:
        """`page` plus the size of the four sections, from one single scan (6.6.4).

        The counts of ``proposals`` and ``ambiguous`` are None if the scan was truncated."""
        first, last = self._checked(actor, start, end, section, kind, page)
        with self._factory() as session:
            counts: dict[str, int | None] = {
                "applied": self._stored_total(session, m.MatchStatus.APPLIED, kind),
                "dismissed": self._stored_total(session, m.MatchStatus.DISMISSED, kind),
            }
            if section in ("applied", "dismissed"):
                shown = self._stored_page(session, section, kind, page)
            else:
                shown = None
            found, securities = self._scans(session, first, last, kind)
            if found.truncated:
                counts["proposals"] = counts["ambiguous"] = None
                if shown is None:
                    shown = MatchPage(_section(section), [], 1, 1, 0, True)
            else:
                for name in ("proposals", "ambiguous"):
                    counts[name] = len(self._groups(found, first, last, name, kind)) + len(
                        securities.proposals if name == "proposals" else securities.ambiguous
                    )
                if shown is None:
                    shown = self._computed_page(
                        session, found, securities, first, last, section, kind, page
                    )
        return shown, {name: counts[name] for name in SECTIONS}

    def older(self, actor: Actor, *, before: date, kind: PageKind = "all") -> OlderWindow | None:
        """Undecided proposals or ambiguous legs from the oldest movement to the day before
        ``before`` (at most ``SCAN_TOTAL_MAX_DAYS``), so the screen can say that older proposals
        are left out of the window it shows: a charge still counted twice in the cash account must
        not hide behind the default year. ``viewer`` or ``admin``.
        """
        require_viewer(actor)
        if kind not in _PAGE_KINDS:
            raise ImportError_("E_RANGE", "kind")
        with self._factory() as session:
            version = _ledger_version(session)
        now = time.monotonic()
        with self._older_lock:
            hit = self._older.get((kind, before))
            if hit is not None and hit[0] == version and now - hit[1] < OLDER_CACHE_SECONDS:
                return hit[2]
        result = self._older_uncached(before, kind, deadline=now + OLDER_MAX_SECONDS)
        with self._older_lock:
            if len(self._older) >= OLDER_CACHE_SIZE:
                self._older.clear()
            self._older[(kind, before)] = (version, now, result)
        return result

    def _older_uncached(self, before: date, kind: str, *, deadline: float) -> OlderWindow | None:
        last = before - timedelta(days=1)
        first = last - timedelta(days=SCAN_TOTAL_MAX_DAYS)
        with self._factory() as session:
            earliest = session.scalar(select(func.min(m.Movement.trade_date)))
            if earliest is None or earliest > last:
                return None
            first = max(first, earliest)
            found, securities = self._scans(session, first, last, kind, deadline=deadline)
            if found.truncated or securities.truncated:
                return OlderWindow(first, last, None)  # "there are older ones", without a number
            count = (
                sum(
                    len(self._groups(found, first, last, name, kind))
                    for name in ("proposals", "ambiguous")
                )
                + len(securities.proposals)
                + len(securities.ambiguous)
            )
        return OlderWindow(first, last, count) if count else None

    def _checked(
        self,
        actor: Actor,
        start: date | None,
        end: date | None,
        section: str,
        kind: str,
        page: int,
    ) -> tuple[date, date]:
        require_viewer(actor)
        if section not in SECTIONS:
            raise ImportError_("E_RANGE", "section")
        if kind not in _PAGE_KINDS:
            raise ImportError_("E_RANGE", "kind")
        if page < 1:
            raise ImportError_("E_RANGE", "page")
        last = end if end is not None else self._today()
        first = start if start is not None else last - timedelta(days=365)
        if first > last or (last - first).days > SCAN_TOTAL_MAX_DAYS:
            raise MatchError("E_SCAN_RANGE")
        return first, last

    @classmethod
    def _scans(
        cls, session: Session, start: date, end: date, kind: str, *, deadline: float | None = None
    ) -> tuple[Scan, GroupScan]:
        """The pairs and the securities groups of the window, worked out in pieces of at most
        ``SCAN_MAX_SPAN_DAYS`` (each one reads its own margins, so a pair across two pieces is
        found by the piece of its first side). Each piece counts for ``SCAN_MAX``; when one
        exceeds it the whole scan is ``truncated``. Before the oldest movement nothing is read."""
        earliest = session.scalar(select(func.min(m.Movement.trade_date)))
        if earliest is not None:
            start = max(start, earliest)
        if earliest is None or start > end:
            return Scan(MatchResult((), ()), False, {}), GroupScan()
        pieces: list[tuple[date, date]] = []
        last = end
        while last >= start:
            first = max(start, last - timedelta(days=SCAN_MAX_SPAN_DAYS))
            pieces.append((first, last))
            last = first - timedelta(days=1)
        with (
            (
                closing(Universe(session, start - _SCAN_MARGIN, end + _SCAN_MARGIN))
                if kind != "security"
                else nullcontext()
            ) as universe,
            (
                closing(GroupUniverse(session, start, end))
                if kind in ("all", "security")
                else nullcontext()
            ) as securities,
        ):
            return cls._scan_pieces(session, universe, securities, pieces, deadline)

    @classmethod
    def _scan_pieces(
        cls,
        session: Session,
        universe: Universe | None,
        groups: GroupUniverse | None,
        pieces: Sequence[tuple[date, date]],
        deadline: float | None,
    ) -> tuple[Scan, GroupScan]:
        if len(pieces) == 1:
            return cls._scan_piece(session, universe, groups, *pieces[0])
        proposals: list[MatchProposal] = []
        ambiguous: list[AmbiguousLeg] = []
        dates: dict[MatchSideRef, date] = {}
        rows: list[GroupRow] = []
        open_legs: list[AmbiguousGroup] = []
        group_truncated = False
        for first, last in pieces:  # newest piece first, like the proposals of one piece
            if deadline is not None and time.monotonic() > deadline:
                return Scan(MatchResult((), ()), True, {}), GroupScan()
            found, securities = cls._scan_piece(session, universe, groups, first, last)
            if found.truncated:
                return Scan(MatchResult((), ()), True, {}), GroupScan()
            proposals += [
                p for p in found.result.proposals if first <= found.dates[p.key.first] <= last
            ]
            ambiguous += [a for a in found.result.ambiguous if first <= found.dates[a.ref] <= last]
            dates.update(found.dates)
            rows[:0] = securities.proposals  # the groups go oldest first
            open_legs[:0] = securities.ambiguous
            group_truncated = group_truncated or securities.truncated
        rows.sort(key=lambda g: g.doubtful)  # stable: the normal ones first, as in one piece
        return (
            Scan(MatchResult(tuple(proposals), tuple(ambiguous)), False, dates),
            GroupScan(tuple(rows), tuple(open_legs), group_truncated),
        )

    @staticmethod
    def _scan_piece(
        session: Session,
        universe: Universe | None,
        groups: GroupUniverse | None,
        start: date,
        end: date,
    ) -> tuple[Scan, GroupScan]:
        found = (
            Scan(MatchResult((), ()), False, {})
            if universe is None
            else scan(session, start, end, universe=universe)
        )
        if found.truncated or groups is None:
            return found, GroupScan()
        securities = groups.scan(start, end, room=SCAN_MAX - len(found.dates))
        if securities.too_many:
            return Scan(MatchResult((), ()), True, {}), GroupScan()
        return found, securities

    @staticmethod
    def _groups(
        found: Scan, start: date, end: date, section: str, kind: str
    ) -> list[tuple[MatchSideRef | None, list[MatchProposal]]]:
        """The proposals one by one, or each ambiguous leg with its candidates."""

        def wanted(p: MatchProposal) -> bool:
            return kind == "all" or p.key.kind == kind

        def inside(ref: MatchSideRef) -> bool:
            return start <= found.dates[ref] <= end

        if section == "proposals":
            return [
                (None, [p]) for p in found.result.proposals if wanted(p) and inside(p.key.first)
            ]
        groups: list[tuple[MatchSideRef | None, list[MatchProposal]]] = []
        for leg in found.result.ambiguous:
            shown = [p for p in leg.candidates if wanted(p)]
            if shown and inside(leg.ref):
                groups.append((leg.ref, shown))
        return groups

    @staticmethod
    def _stored_total(session: Session, status: m.MatchStatus, kind: str) -> int:
        where = _stored_where(status, kind)
        return int(
            session.scalar(select(func.count()).select_from(m.MovementMatch).where(*where)) or 0
        )

    def _computed_page(
        self,
        session: Session,
        found: Scan,
        securities: GroupScan,
        start: date,
        end: date,
        section: str,
        kind: str,
        page: int,
    ) -> MatchPage:
        pairs = self._groups(found, start, end, section, kind)
        ambiguous = section == "ambiguous"
        groups: Sequence[GroupRow] = () if ambiguous else securities.proposals
        open_legs: Sequence[AmbiguousGroup] = securities.ambiguous if ambiguous else ()
        total = len(pairs) + len(groups) + len(open_legs)
        pages = max(1, -(-total // PAGE_SIZE))
        first, last = (page - 1) * PAGE_SIZE, page * PAGE_SIZE
        chosen = pairs[first:last]
        rest = (max(0, first - len(pairs)), max(0, last - len(pairs)))
        wanted_ids = {
            side
            for _, group in chosen
            for p in group
            for side in (p.key.first, p.key.second)
            if isinstance(side, int)
        }
        views = _views(session, wanted_ids)
        rows = [
            MatchRow(
                p.key, p.action, p.days, views[_int(p.key.first)], views[_int(p.key.second)],
                leg=None if leg is None else format_side(leg),
            )
            for leg, group in chosen
            for p in group
        ]  # fmt: skip
        return MatchPage(
            _section(section), rows, page, pages, total, False,
            groups=groups[rest[0] : rest[1]],
            ambiguous_groups=open_legs[rest[0] : rest[1]],
            groups_truncated=securities.truncated,
        )  # fmt: skip

    def _stored_page(self, session: Session, section: str, kind: str, page: int) -> MatchPage:
        status = m.MatchStatus.APPLIED if section == "applied" else m.MatchStatus.DISMISSED
        where = _stored_where(status, kind)
        total = int(
            session.scalar(select(func.count()).select_from(m.MovementMatch).where(*where)) or 0
        )
        found = list(
            session.scalars(
                select(m.MovementMatch)
                .where(*where)
                .order_by(m.MovementMatch.created_at.desc(), m.MovementMatch.id.desc())
                .limit(PAGE_SIZE)
                .offset((page - 1) * PAGE_SIZE)
            )
        )
        pairs = [x for x in found if x.kind is not m.MatchKind.SECURITY_TRANSFER]
        ids = {x for row in pairs for x in (row.first_id, row.second_id) if x is not None}
        views = _views(session, ids)
        rows = [self._stored_row(row, views) for row in pairs]
        groups = stored_rows(session, [x for x in found if x.kind is m.MatchKind.SECURITY_TRANSFER])
        pages = max(1, -(-total // PAGE_SIZE))
        return MatchPage(_section(section), rows, page, pages, total, False, groups=groups)

    @staticmethod
    def _stored_row(row: m.MovementMatch, views: Mapping[int, MatchSideView]) -> MatchRow:
        kind = _kind(row.kind)
        first = views[row.first_id]
        if row.second_id is not None:
            second = views[row.second_id]
            key = MatchKey(kind, row.first_id, row.second_id)
        else:  # an applied charge: the line only lives in ``original``
            original = MatchOriginal.model_validate_json(row.original or "{}")
            line = original.absorbed
            if line is None:  # pragma: no cover - a charge row always carries its line
                raise MatchError("E_MATCH_NOT_FOUND")
            second = MatchSideView(
                line.id, None, line.account_id, line.trade_date, line.type, line.amount,
                line.currency, line.description, None, line.category_id,
            )  # fmt: skip
            key = MatchKey(kind, row.first_id, SourceRef(0, 0, None))  # a line that is gone
        days = abs((second.trade_date - first.trade_date).days)
        return MatchRow(
            key, _action(row.action), days, first, second, match_id=row.id,
            created_at=row.created_at, origin="import" if row.import_batch_id else "screen",
        )  # fmt: skip

    # ------------------------------------------------------------------ the screen: actions

    def pair_cash(self, first_id: int, second_id: int, actor: Actor) -> int | None:
        """Pair a ``withdrawal`` and a ``contribution`` of two cash accounts as a transfer, as an
        applied match that can be undone (0.1.0.dev10). ``None`` if they are not both of those
        types (the caller pairs ``transfer_out`` and ``transfer_in`` the old way). A refusal says
        which rule fails: the codes of ``pairing_error`` or ``E_PAIR_NOT_ELIGIBLE``."""
        require_admin(actor)
        cash = (MT.CONTRIBUTION, MT.WITHDRAWAL)
        touched: dict[int, date] = {}
        with acting_as(actor), self._factory.begin() as session:
            a, b = session.get(m.Movement, first_id), session.get(m.Movement, second_id)
            if a is None or b is None or a.id == b.id:
                raise MatchError("E_NOT_FOUND")
            if a.type not in cash or b.type not in cash:
                if {a.type, b.type} <= {MT.TRANSFER_IN, MT.TRANSFER_OUT}:
                    return None
                raise MatchError("E_PAIR_TYPES")
            if a.type is b.type:
                raise MatchError("E_PAIR_TYPES")
            out, inn = (a, b) if a.type is MT.WITHDRAWAL else (b, a)
            legs = [
                PairLeg(kind, x.instrument_id is not None, x.units, x.amount, x.currency,
                        x.trade_date, x.value_date)
                for kind, x in ((MT.TRANSFER_OUT, out), (MT.TRANSFER_IN, inn))
            ]  # fmt: skip
            if (problem := pairing_error(*legs)) is not None:
                raise MatchError(problem)
            if out.account_id == inn.account_id:
                raise MatchError("E_PAIR_SAME_ACCOUNT")
            if len(stored_legs(session, ids=[out.id, inn.id])) != 2:
                raise MatchError("E_PAIR_NOT_ELIGIBLE")
            match_id = apply_pair(
                session, MatchKey("transfer", out.id, inn.id), actor=actor, batch_id=None,
                touched=touched, code="E_PAIR_NOT_ELIGIBLE", max_days=MAX_PAIR_DAYS,
                early_days=MATCH_EARLY_DAYS,
            )  # fmt: skip
        self._invalidate(touched)
        log_event(_log, logging.INFO, "match.apply", match_id=match_id, kind="transfer")
        return match_id

    def apply(
        self, key: MatchKey, actor: Actor, *, expected_action: ChargeAction | None = None
    ) -> int:
        """Accept a pair of stored movements. Returns the id of the ``applied`` row."""
        require_admin(actor)
        _stored_only(key)
        touched: dict[int, date] = {}
        with acting_as(actor), self._factory.begin() as session:
            match_id = apply_pair(
                session, key, actor=actor, batch_id=None, expected_action=expected_action,
                touched=touched,
            )  # fmt: skip
        self._invalidate(touched)
        log_event(_log, logging.INFO, "match.apply", match_id=match_id, kind=key.kind)
        return match_id

    def apply_many(
        self,
        actor: Actor,
        *,
        start: date | None,
        end: date | None,
        kind: PageKind = "all",
        keys: Collection[str] = (),
        groups: Collection[str] = (),
        all_safe: bool = False,
        ack: bool = False,
    ) -> BulkApplied:
        """Accept several proposals of one window at once (6.6.4 bis), in one transaction.

        ``all_safe``: every proposal of the window that is not doubtful (pairs and securities
        groups). Otherwise the marked ones (``keys`` of pairs, ``groups`` of securities groups, as
        their text forms); a doubtful one among them needs ``ack``. The proposals are computed
        again here: a marked one that is no longer proposed is skipped and counted."""
        require_admin(actor)
        first, last = self._checked(actor, start, end, "proposals", kind, 1)
        if len(keys) + len(groups) > BULK_MAX:
            raise ImportError_("E_RANGE", "keys")
        touched: dict[int, date] = {}
        with acting_as(actor), self._factory.begin() as session:
            found, securities = self._scans(session, first, last, kind)
            if found.truncated:
                raise MatchError("E_SCAN_TRUNCATED")
            pairs = {
                p.key.format(): p
                for _, group in self._groups(found, first, last, "proposals", kind)
                for p in group
            }
            rows = {g.key.format(): g for g in securities.proposals if g.key is not None}
            if all_safe:
                chosen = [p for p in pairs.values() if not p.doubtful]
                chosen_groups = [g for g in rows.values() if not g.doubtful]
            else:
                chosen = [pairs[k] for k in dict.fromkeys(keys) if k in pairs]
                chosen_groups = [rows[k] for k in dict.fromkeys(groups) if k in rows]
            skipped = (
                0
                if all_safe
                else len(set(keys)) + len(set(groups)) - len(chosen) - len(chosen_groups)
            )
            if len(chosen) + len(chosen_groups) > BULK_MAX:
                raise ImportError_("E_RANGE", "keys")
            doubtful = any(p.doubtful for p in chosen) or any(g.doubtful for g in chosen_groups)
            if doubtful and not ack:
                raise MatchError("E_GROUP_NEEDS_ACK")
            for p in chosen:
                apply_pair(
                    session, p.key, actor=actor, batch_id=None, expected_action=p.action,
                    touched=touched,
                )  # fmt: skip
            for g in chosen_groups:
                if g.key is None:  # pragma: no cover - filtered above
                    continue
                apply_group_in(
                    session, g.key, ack=ack, signature=g.signature, actor=actor, touched=touched
                )
        self._invalidate(touched)
        applied = len(chosen) + len(chosen_groups)
        log_event(_log, logging.INFO, "match.apply_many", applied=applied, skipped=skipped)
        return BulkApplied(applied, skipped)

    def batch_window(self, batch_id: int, actor: Actor) -> tuple[date, date] | None:
        """The window of "Posibles traspasos" around what a committed import wrote: its dates
        widened by the matching window on both sides (6.6.4 bis), or None if it wrote nothing."""
        require_viewer(actor)
        with self._factory() as session:
            low, high = session.execute(
                select(func.min(m.Movement.trade_date), func.max(m.Movement.trade_date)).where(
                    m.Movement.import_batch_id == batch_id
                )
            ).one()
        if low is None or high is None:
            return None
        margin = timedelta(days=2 * MATCH_MAX_DAYS + MATCH_DATE_SLACK)
        start, end = low - margin, min(high + margin, self._today())
        if (end - start).days > PENDING_MAX_DAYS:  # a long import: its most recent part
            start = end - timedelta(days=PENDING_MAX_DAYS)
        return start, max(start, end)

    def pending(self, actor: Actor, *, start: date, end: date) -> PendingCounts:
        """How many proposals of a window are still undecided: the safe ones, the doubtful ones
        and the ambiguous legs (6.6.4 bis). ``truncated`` if the window has too many movements."""
        first, last = self._checked(actor, start, end, "proposals", "all", 1)
        if (last - first).days > PENDING_MAX_DAYS:
            raise MatchError("E_SCAN_RANGE")
        with self._factory() as session:
            found, securities = self._scans(session, first, last, "all")
        if found.truncated:
            return PendingCounts(0, 0, 0, truncated=True)
        pairs = [p for _, g in self._groups(found, first, last, "proposals", "all") for p in g]
        legs = self._groups(found, first, last, "ambiguous", "all")
        safe = sum(not p.doubtful for p in pairs) + sum(
            not g.doubtful for g in securities.proposals
        )
        doubtful = sum(p.doubtful for p in pairs) + sum(g.doubtful for g in securities.proposals)
        return PendingCounts(safe, doubtful, len(legs) + len(securities.ambiguous))

    def pending_items(self, actor: Actor, *, start: date, end: date) -> list[PendingItem]:
        """What `pending` counts, one by one, so that the Summary can date them and the check of
        a portfolio can tell which are its own. Empty when the window has too many movements."""
        first, last = self._checked(actor, start, end, "proposals", "all", 1)
        with self._factory() as session:
            found, securities = self._scans(session, first, last, "all")
        if found.truncated:
            return []

        def ids(*values: object) -> tuple[int, ...]:
            return tuple(v for v in values if isinstance(v, int))

        out: list[PendingItem] = []
        for _ref, group in self._groups(found, first, last, "proposals", "all"):
            for p in group:
                out.append(
                    PendingItem(
                        p.key.kind, found.dates[p.key.first], ids(p.key.first, p.key.second)
                    )
                )
        for ref, group in self._groups(found, first, last, "ambiguous", "all"):
            if ref is None:  # pragma: no cover - an ambiguous group always has its leg
                continue
            out.append(PendingItem(group[0].key.kind, found.dates[ref], ids(ref)))
        for row in securities.proposals:
            legs = (row.single, *row.many)
            out.append(
                PendingItem("security", row.single.trade_date, ids(*(x.movement_id for x in legs)))
            )
        for open_leg in securities.ambiguous:
            single = open_leg.single
            out.append(PendingItem("security", single.trade_date, ids(single.movement_id)))
        return out

    def undo_many(self, match_ids: Collection[int], actor: Actor) -> int:
        """Undo several applied matches (the Applied tab, 6.6.4 bis). Returns how many."""
        require_admin(actor)
        if len(match_ids) > BULK_MAX:
            raise ImportError_("E_RANGE", "ids")
        wanted = set(match_ids)
        with self._factory() as session:  # all of them exist and are applied, before any undo
            found = set(
                session.scalars(
                    select(m.MovementMatch.id).where(
                        m.MovementMatch.id.in_(wanted),
                        m.MovementMatch.status == m.MatchStatus.APPLIED,
                    )
                )
            )
        if found != wanted:
            raise MatchError("E_MATCH_NOT_FOUND")
        for match_id in dict.fromkeys(match_ids):
            self.undo(match_id, actor)
        return len(set(match_ids))

    def dismiss(self, key: MatchKey, actor: Actor) -> int:
        """Dismiss a pair of stored movements (it is not proposed again). Idempotent."""
        require_admin(actor)
        _stored_only(key)
        with acting_as(actor), self._factory.begin() as session:
            existing = session.scalar(
                select(m.MovementMatch.id).where(
                    m.MovementMatch.status == m.MatchStatus.DISMISSED,
                    m.MovementMatch.kind == m.MatchKind(key.kind),
                    m.MovementMatch.first_id == key.first,
                    m.MovementMatch.second_id == key.second,
                )
            )
            if existing is not None:
                return existing
            self._require_relation(session, key)
            match_id, _created = record_dismissal(session, key, batch_id=None, actor=actor)
        log_event(_log, logging.INFO, "match.dismiss", match_id=match_id, kind=key.kind)
        return match_id

    @staticmethod
    def _require_relation(session: Session, key: MatchKey) -> None:
        first, second = _int(key.first), _int(key.second)
        leg = stored_legs(session, ids=[second])
        if key.kind == "transfer":
            other = stored_legs(session, ids=[first])
            ok = bool(leg and other and relation(other[0].leg, leg[0].leg) is not None)
        else:
            ops = stored_ops(session, ids=[first])
            ok = bool(leg and ops and relation(ops[0].op, leg[0].leg) is not None)
        if not ok:
            raise MatchError("E_MATCH_NOT_ELIGIBLE")

    # ------------------------------------------------------------------ securities groups (6.8)

    def apply_group(
        self, key: GroupKey, actor: Actor, *, ack: bool = False, signature: str | None = None
    ) -> int:
        """Accept a group (or pair) of stored securities movements. ``signature``: of the row
        the user saw; another one now is ``E_MATCH_STALE``."""
        require_admin(actor)
        touched: dict[int, date] = {}
        with acting_as(actor), self._factory.begin() as session:
            match_id = apply_group_in(
                session, key, ack=ack, signature=signature, actor=actor, touched=touched
            )
        self._invalidate(touched)
        log_event(_log, logging.INFO, "match.apply", match_id=match_id, kind="security_transfer")
        return match_id

    def dismiss_group(self, key: GroupKey, actor: Actor) -> int:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            match_id = dismiss_group_in(session, key, actor=actor)
        log_event(_log, logging.INFO, "match.dismiss", match_id=match_id, kind="security_transfer")
        return match_id

    def compose_candidates(
        self, single_id: int, actor: Actor
    ) -> tuple[GroupLegView, tuple[GroupLegView, ...]]:
        """«Componer a mano» from a stored securities transfer without pair."""
        require_admin(actor)
        with self._factory() as session:
            return compose(session, single_id)

    def undo(self, match_id: int, actor: Actor) -> int:
        """Undo an applied match; the pair is left dismissed. Returns the id of the dismissal."""
        require_admin(actor)
        touched: dict[int, date] = {}
        with acting_as(actor), self._factory.begin() as session:
            row = session.get(m.MovementMatch, match_id)
            if row is None or row.status is not m.MatchStatus.APPLIED:
                raise MatchError("E_MATCH_NOT_FOUND")
            if row.kind is m.MatchKind.SECURITY_TRANSFER:
                dismissed_id = self._undo_group_screen(session, row, actor, touched)
                kind: str = "security_transfer"
            else:
                dismissed_id, kind = self._undo_pair_screen(session, row, actor, touched)
        self._invalidate(touched)
        log_event(_log, logging.INFO, "match.undo", match_id=match_id, kind=kind)
        return dismissed_id

    @staticmethod
    def _undo_group_screen(
        session: Session, row: m.MovementMatch, actor: Actor, touched: dict[int, date]
    ) -> int:
        _none, ids = _undo_row(session, row, rollback_of=None, touched=touched)
        _group_audit(session, AuditAction.MATCH_UNDO, row, ids, actor)
        first_id, shape, quality, key = row.first_id, row.shape, row.quality, row.legs_key
        session.delete(row)
        session.flush()
        match = m.MovementMatch
        existing = session.scalar(
            select(match.id).where(
                match.kind == m.MatchKind.SECURITY_TRANSFER,
                match.status == m.MatchStatus.DISMISSED,
                match.first_id == first_id,
                match.legs_key == key,
            )
        )
        if existing is not None:
            return existing
        left = match(
            kind=m.MatchKind.SECURITY_TRANSFER,
            status=m.MatchStatus.DISMISSED,
            first_id=first_id,
            shape=shape,
            quality=quality,
            legs_key=key,
            created_by=_actor_text(actor),
        )
        session.add(left)
        session.flush()
        return left.id

    @staticmethod
    def _undo_pair_screen(
        session: Session, row: m.MovementMatch, actor: Actor, touched: dict[int, date]
    ) -> tuple[int, str]:
        match_id = row.id
        kind, action = _kind(row.kind), _action(row.action)
        batch_id = row.import_batch_id
        pair, ids = _undo_row(session, row, rollback_of=None, touched=touched)
        session.delete(row)
        session.flush()
        _audit(
            session, AuditAction.MATCH_UNDO, match_id, kind=kind, charge_action=action,
            movement_ids=ids, batch_id=batch_id, origin="screen", actor=actor,
        )  # fmt: skip
        if pair is None:  # pragma: no cover - only a rollback leaves no line to point at
            raise MatchError("E_MATCH_NOT_FOUND")
        dismissed_id, _ = record_dismissal(session, pair, batch_id=None, actor=actor, audit=False)
        return dismissed_id, kind

    def restore(self, match_id: int, actor: Actor) -> None:
        """Propose a dismissed pair again: delete its ``dismissed`` row."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = session.get(m.MovementMatch, match_id)
            if row is None or row.status is not m.MatchStatus.DISMISSED:
                raise MatchError("E_MATCH_NOT_FOUND")
            ids = [row.first_id] + ([] if row.second_id is None else [row.second_id])
            if row.kind is m.MatchKind.SECURITY_TRANSFER:
                kind: str = "security_transfer"  # only the single leg of a dismissal is known
                _group_audit(session, AuditAction.MATCH_RESTORE, row, ids, actor)
                session.delete(row)
            else:
                pair_kind, batch_id = _kind(row.kind), row.import_batch_id
                kind = pair_kind
                session.delete(row)
                session.flush()
                _audit(
                    session, AuditAction.MATCH_RESTORE, match_id, kind=pair_kind,
                    charge_action=None, movement_ids=ids, batch_id=batch_id, origin="screen",
                    actor=actor,
                )  # fmt: skip
        log_event(_log, logging.INFO, "match.restore", match_id=match_id, kind=kind)

    # ------------------------------------------------------------------ for the importer

    def apply_in(
        self,
        session: Session,
        key: MatchKey,
        *,
        batch_id: int | None,
        written: Mapping[SourceRef, int],
        actor: Actor,
        file_rows: Mapping[SourceRef, FileRowInfo] | None = None,
        touched: dict[int, date] | None = None,
        expected_action: ChargeAction | None = None,
    ) -> int:
        """Apply a pair inside the commit transaction of ``batch_id`` (``written``: row -> id).

        ``file_rows`` describes the rows of the file that take part. Stored sides are revalidated;
        a pair that is no longer valid is ``E_MATCH_STALE`` and the whole commit is refused.
        """
        return apply_pair(
            session, key, actor=actor, batch_id=batch_id, written=written,
            file_rows=file_rows, touched=touched, code="E_MATCH_STALE",
            expected_action=expected_action,
        )  # fmt: skip

    def dismiss_in(
        self,
        session: Session,
        key: MatchKey,
        *,
        batch_id: int | None,
        written: Mapping[SourceRef, int],
        actor: Actor,
    ) -> bool:
        """Store the dismissal of a pair of the batch if both sides exist as movements after the
        commit (a pair with an absorbed line is not stored). Returns whether a row was written."""
        sides: list[int] = []
        for ref in (key.first, key.second):
            movement_id = ref if isinstance(ref, int) else written.get(ref)
            if movement_id is None:
                return False
            sides.append(movement_id)
        if session.get(m.Movement, sides[0]) is None or session.get(m.Movement, sides[1]) is None:
            return False
        _id, created = record_dismissal(
            session, MatchKey(key.kind, sides[0], sides[1]), batch_id=batch_id, actor=actor
        )
        return created

    def undo_for_rollback(
        self, session: Session, batch_id: int, *, touched: dict[int, date] | None = None
    ) -> int:
        """6.6.5, steps 1 and 2 (and the dismissals of step 3): reject the revert if another
        applied match depends on the batch (``E_BATCH_HAS_MATCHES``), undo the matches the batch
        created in what is not its own, and drop its dismissals. Returns the matches undone."""
        mine = select(m.Movement.id).where(m.Movement.import_batch_id == batch_id)
        dependent = session.scalar(
            select(m.MovementMatch.id)
            .where(
                m.MovementMatch.status == m.MatchStatus.APPLIED,
                or_(
                    m.MovementMatch.import_batch_id.is_(None),
                    m.MovementMatch.import_batch_id != batch_id,
                ),
                or_(
                    m.MovementMatch.first_id.in_(mine),
                    m.MovementMatch.second_id.in_(mine),
                    m.MovementMatch.absorbed_batch_id == batch_id,
                    m.MovementMatch.id.in_(
                        select(m.MovementMatchLeg.match_id).where(
                            m.MovementMatchLeg.movement_id.in_(mine)
                        )
                    ),
                ),
            )
            .limit(1)
        )
        if dependent is not None:
            raise MatchError("E_BATCH_HAS_MATCHES")
        created = list(
            session.scalars(
                select(m.MovementMatch)
                .where(
                    m.MovementMatch.status == m.MatchStatus.APPLIED,
                    m.MovementMatch.import_batch_id == batch_id,
                )
                .order_by(m.MovementMatch.id)
            )
        )
        for row in created:
            _undo_row(session, row, rollback_of=batch_id, touched=touched)
            session.delete(row)
        session.flush()
        for row in list(
            session.scalars(
                select(m.MovementMatch).where(
                    m.MovementMatch.status == m.MatchStatus.DISMISSED,
                    m.MovementMatch.import_batch_id == batch_id,
                )
            )
        ):
            session.delete(row)
        session.flush()
        return len(created)

    def tombstones(self, session: Session, account_ids: AbstractSet[int]) -> set[tuple[int, str]]:
        """(account, dedupe key) of the lines absorbed by applied charges (6.6.3)."""
        return tombstone_set(session, account_ids)

    def guard(self, session: Session, movement_id: int) -> None:
        """``E_MOVEMENT_HAS_MATCH`` if the movement is part of an applied match (6.6.5)."""
        guard_movement(session, movement_id)

    # ------------------------------------------------------------------ cache

    def _invalidate(self, touched: Mapping[int, date]) -> None:
        if touched:
            SqlLedgerRepository(self._factory).invalidate_cache(
                frozenset(touched), min(touched.values())
            )


def _stored_where(status: m.MatchStatus, kind: str) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = [m.MovementMatch.status == status]
    if kind == "security":
        where.append(m.MovementMatch.kind == m.MatchKind.SECURITY_TRANSFER)
    elif kind != "all":
        where.append(m.MovementMatch.kind == m.MatchKind(kind))
    return where


def _stored_only(key: MatchKey) -> None:
    if not isinstance(key.first, int) or not isinstance(key.second, int):
        raise ImportError_("E_RANGE", "key")


def _int(ref: MatchSideRef) -> int:
    if not isinstance(ref, int):  # pragma: no cover - callers check with _stored_only
        raise ImportError_("E_RANGE", "key")
    return ref


def _views(session: Session, ids: Collection[int]) -> dict[int, MatchSideView]:
    out: dict[int, MatchSideView] = {}
    for chunk in _chunks(sorted(ids)):
        for mv in session.scalars(select(m.Movement).where(m.Movement.id.in_(chunk))):
            out[mv.id] = MatchSideView(
                mv.id, None, mv.account_id, mv.trade_date, mv.type, mv.amount, mv.currency,
                mv.description, mv.instrument_id, mv.category_id,
                mv.units if mv.instrument_id is not None else None,
            )  # fmt: skip
    return out


__all__ = [
    "AMBIGUOUS_SHOWN",
    "MATCH_LOOKUP_MAX",
    "AbsorbedLine",
    "AmbiguousLeg",
    "FileRowInfo",
    "MatchError",
    "MatchOriginal",
    "MatchOriginalLeg",
    "MatchPage",
    "MatchRow",
    "MatchService",
    "MatchSideView",
    "StoredLeg",
    "StoredOp",
    "apply_pair",
    "dismissed_pairs",
    "format_side",
    "guard_movement",
    "in_group",
    "record_dismissal",
    "scan",
    "stored_legs",
    "stored_ops",
    "tombstone_set",
]


def _section(section: str) -> Literal["proposals", "ambiguous", "applied", "dismissed"]:
    return cast("Literal['proposals', 'ambiguous', 'applied', 'dismissed']", section)
