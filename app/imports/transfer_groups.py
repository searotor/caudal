"""Securities transfers 1-to-N and N-to-1: the pure detector (SPEC 6.8.1 to 6.8.5, 6.8.11).

Shared by the import preview and the "Posibles traspasos" screen. No database, no I/O, no float,
and deterministic: the result depends only on the data (values, dates, row orders, ids), never on
the order in which the legs arrive. It only proposes.

The work is bounded: every candidate evaluated as a pair and every node of the subset search
counts for ``GROUP_NODE_BUDGET_LEG`` (per single leg: "search limited") and ``GROUP_NODE_BUDGET``
(per call: nothing is proposed). Candidate lists are built from indexes by row position, date and
value, never by comparing every leg with every leg. Nothing here logs.
"""

from __future__ import annotations

import hashlib
import re
from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Final, Literal

from app.core.types import Money, Units
from app.imports.matching import AMBIGUOUS_SHOWN, MatchSideRef, ref_order
from app.imports.types import ImportError_, SourceRef

GroupShape = Literal["one_to_many", "many_to_one"]
GroupQuality = Literal["exact", "near", "estimated", "cross", "manual"]
ValueSource = Literal["declared", "estimated"]

GROUP_MAX_LEGS: Final = 12
GROUP_CANDIDATES_MAX: Final = 24
GROUP_NODE_BUDGET_LEG: Final = 20_000
GROUP_NODE_BUDGET: Final = 200_000
GROUP_DEFAULT_DAYS: Final = 10
GROUP_WIDE_PCT: Final = Decimal(5)
GROUP_MANUAL_MAX_PCT: Final = Decimal(10)
GROUP_MANUAL_CANDIDATES: Final = 50
GROUP_DEFAULT_TOLERANCE_PCT: Final = Decimal("0.5")
GROUP_SOLUTIONS_MAX: Final = AMBIGUOUS_SHOWN + 1
GROUP_MAX_DAYS: Final = 31  # SPEC 4.2; also the window of a manual composition

QUALITY_RANK: Final[dict[str, int]] = {
    "exact": 0,
    "near": 1,
    "estimated": 2,
    "cross": 3,
    "manual": 4,
}

_ZERO: Final = Decimal(0)
_CENT: Final = Decimal("0.01")
_Q4: Final = Decimal("0.0001")
_HUNDRED: Final = Decimal(100)


@dataclass(frozen=True, slots=True)
class SecurityLeg:
    """An eligible securities leg (6.8.1), already filtered."""

    ref: MatchSideRef
    out: bool
    account_id: int
    institution_id: int
    instrument_id: int | None  # None: a preview row whose instrument is not resolved yet
    trade_date: date
    units: Units  # signed
    value: Money
    value_source: ValueSource
    currency: str
    value_base: Money | None  # rounded to 2 decimals at the rate of the trade date
    order: tuple[int, int, int] | None  # (file or batch, sheet, position); None = no row order
    max_days: int  # window and tolerance of 6.8.5: only those of the single leg count
    tolerance_pct: Decimal


@dataclass(frozen=True, slots=True)
class GroupKey:
    """A group inside a batch or on the screen. ``many``: 1 to 12 legs, in order of the split."""

    shape: GroupShape
    single: MatchSideRef
    many: tuple[MatchSideRef, ...]

    def identity(self) -> tuple[str, MatchSideRef, frozenset[MatchSideRef]]:
        """The same group whatever the order of its legs."""
        return (self.shape, self.single, frozenset(self.many))

    def format(self) -> str:
        return (
            f"{self.shape}:{_format_ref(self.single)}:{','.join(_format_ref(r) for r in self.many)}"
        )


_REF_RE: Final = r"(?:[0-9]{1,15}|s[0-9]{1,6}r[0-9]{1,9})"
_KEY_RE: Final = re.compile(
    rf"(one_to_many|many_to_one):({_REF_RE}):({_REF_RE}(?:,{_REF_RE}){{0,11}})"
)
GROUP_KEY_MAX_CHARS: Final = 400


def _format_ref(ref: MatchSideRef) -> str:
    return str(ref) if isinstance(ref, int) else f"s{ref.sheet}r{ref.row}"


def _parse_ref(text: str) -> MatchSideRef:
    if not text.startswith("s"):
        return int(text)
    sheet, row = text[1:].split("r")
    return SourceRef(int(sheet), int(row), None)


def parse_group_key(text: str) -> GroupKey:
    """``<shape>:<single>:<m1>,<m2>``; anything else is ``E_RANGE`` (400), without echo."""
    found = (
        _KEY_RE.fullmatch(text)
        if isinstance(text, str) and len(text) <= GROUP_KEY_MAX_CHARS
        else None
    )
    if found is None:
        raise ImportError_("E_RANGE", "key")
    shape: GroupShape = "one_to_many" if found.group(1) == "one_to_many" else "many_to_one"
    single = _parse_ref(found.group(2))
    many = tuple(_parse_ref(t) for t in found.group(3).split(","))
    if len({single, *many}) != len(many) + 1 or (shape == "many_to_one" and len(many) < 2):
        raise ImportError_("E_RANGE", "key")
    return GroupKey(shape, single, many)


@dataclass(frozen=True, slots=True)
class GroupProposal:
    key: GroupKey
    quality: GroupQuality
    doubtful: bool
    by_row_order: bool
    compare_currency: str
    weights: tuple[Money, ...]  # in the order of key.many
    residual: Money  # sum of the multiple side minus the single leg
    residual_pct: Decimal  # |residual| / single, in %
    days: int


@dataclass(frozen=True, slots=True)
class AmbiguousSingle:
    single: MatchSideRef
    options: Sequence[GroupProposal]  # at most AMBIGUOUS_SHOWN
    limited: bool  # it used up GROUP_NODE_BUDGET_LEG


@dataclass(frozen=True, slots=True)
class GroupResult:
    proposals: Sequence[GroupProposal]
    ambiguous: Sequence[AmbiguousSingle]
    truncated: bool  # GROUP_NODE_BUDGET ran out: nothing is proposed
    nodes: int


def legs_key(movement_ids: Iterable[int]) -> str:
    """SHA-256 of ``security_transfer:`` and the ids of every leg, ascending (6.8.10)."""
    text = "security_transfer:" + ",".join(str(i) for i in sorted(movement_ids))
    return hashlib.sha256(text.encode("ascii")).hexdigest()


# --------------------------------------------------------------------------- the relation


def _dates_ok(single: SecurityLeg, other: SecurityLeg, max_days: int) -> bool:
    out, inn = (single, other) if single.out else (other, single)
    return 0 <= (inn.trade_date - out.trade_date).days <= max_days


def _window(single: SecurityLeg) -> int:
    return max(0, min(single.max_days, GROUP_MAX_DAYS))


def group_relation(
    single: SecurityLeg,
    many: Sequence[SecurityLeg],
    *,
    manual: bool = False,
    base_currency: str = "",
) -> GroupProposal | str:
    """R(s, M) and its class (6.8.1, 6.8.3), or the error code.

    ``manual``: the user composed it (window of 31 days; a group of no automatic class is
    ``manual`` up to 10 %, and only ``exact`` keeps its class). Legs keep the given order.
    ``base_currency`` is named in ``compare_currency`` when the currencies differ.
    """
    n = len(many)
    if not 1 <= n <= GROUP_MAX_LEGS or len({single.ref, *(x.ref for x in many)}) != n + 1:
        return "E_GROUP_INVALID"
    if any(x.out == single.out for x in many) or (not single.out and n < 2):
        return "E_GROUP_INVALID"
    window = GROUP_MAX_DAYS if manual else _window(single)
    if not all(_dates_ok(single, x, window) for x in many):
        return "E_GROUP_INVALID"
    if n >= 2 and any(x.institution_id != single.institution_id for x in many):
        return "E_GROUP_INVALID"
    if all(x.currency == single.currency for x in many):
        currency = single.currency
        base_value = single.value
        weights = tuple(x.value for x in many)
        cross = False
    else:
        converted = [x.value_base for x in many]
        if single.value_base is None or any(v is None for v in converted):
            return "E_GROUP_INVALID"
        currency = base_currency
        base_value = single.value_base
        weights = tuple(v for v in converted if v is not None)
        cross = True
    if base_value <= 0 or any(w <= 0 for w in weights):
        return "E_GROUP_INVALID"
    delta = sum(weights, _ZERO) - base_value
    size = abs(delta) * _HUNDRED
    tolerance = single.tolerance_pct
    wide = max(tolerance, GROUP_WIDE_PCT)
    declared = single.value_source == "declared" and all(x.value_source == "declared" for x in many)
    quality: GroupQuality | None = None
    if declared and not cross and abs(delta) <= _CENT * n:
        quality = "exact"
    elif declared and not cross and size <= base_value * tolerance:
        quality = "near"
    elif not declared and not cross and size <= base_value * wide:
        quality = "estimated"
    elif cross and size <= base_value * wide:
        quality = "cross"
    if manual and quality != "exact":
        if size > base_value * GROUP_MANUAL_MAX_PCT:
            return "E_GROUP_MISMATCH"
        quality = "manual"
    if quality is None:
        return "E_GROUP_INVALID"
    doubtful = quality in ("estimated", "cross", "manual") or (quality == "near" and n >= 2)
    shape: GroupShape = "one_to_many" if single.out else "many_to_one"
    return GroupProposal(
        GroupKey(shape, single.ref, tuple(x.ref for x in many)),
        quality,
        doubtful,
        False,
        currency,
        tuple(w.quantize(_Q4, ROUND_HALF_EVEN) for w in weights),
        delta.quantize(_Q4, ROUND_HALF_EVEN),
        (size / base_value).quantize(_Q4, ROUND_HALF_EVEN),
        max(abs((x.trade_date - single.trade_date).days) for x in many),
    )


# --------------------------------------------------------------------------- indexes


def _file_key(leg: SecurityLeg) -> tuple[int, int] | None:
    return None if leg.order is None else (leg.order[0], leg.order[1])


def _leg_order(leg: SecurityLeg) -> tuple[int, tuple[int, int, int]]:
    """Row order, then id or row (the last tie-break of every ordering)."""
    return (0, leg.order) if leg.order is not None else (1, ref_order(leg.ref))


_Ranked = Mapping[Any, list[tuple[Decimal, SecurityLeg]]]
_RankedKeys = Mapping[Any, list[Decimal]]


class _Index:
    """The legs not taken, indexed by direction: by row, by date and by value."""

    def __init__(self, legs: Sequence[SecurityLeg]) -> None:
        self.rows: dict[tuple[int, int, int], SecurityLeg] = {}
        positions: dict[tuple[bool, int, int, tuple[int, int]], list[tuple[int, SecurityLeg]]] = (
            defaultdict(list)
        )
        dates: dict[tuple[bool, date], list[SecurityLeg]] = defaultdict(list)
        entity_dates: dict[tuple[bool, int, date], list[SecurityLeg]] = defaultdict(list)
        # by value, one bucket per day: a search never walks a leg outside its window
        values: dict[tuple[bool, str, str, int], list[tuple[Decimal, SecurityLeg]]] = defaultdict(
            list
        )
        base: dict[tuple[bool, str, int], list[tuple[Decimal, SecurityLeg]]] = defaultdict(list)
        for leg in legs:
            if leg.order is not None:
                self.rows[leg.order] = leg
                key = (leg.out, leg.institution_id, leg.trade_date.toordinal())
                positions[(key[0], key[1], key[2], (leg.order[0], leg.order[1]))].append(
                    (leg.order[2], leg)
                )
            dates[(leg.out, leg.trade_date)].append(leg)
            entity_dates[(leg.out, leg.institution_id, leg.trade_date)].append(leg)
            day = leg.trade_date.toordinal()
            values[(leg.out, leg.currency, leg.value_source, day)].append((leg.value, leg))
            if leg.value_base is not None:
                base[(leg.out, leg.currency, day)].append((leg.value_base, leg))
        for bucket in positions.values():
            bucket.sort(key=lambda t: t[0])
        for group in (*dates.values(), *entity_dates.values()):
            group.sort(key=_leg_order)
        for ranked in (*values.values(), *base.values()):
            ranked.sort(key=lambda t: (t[0], _leg_order(t[1])))
        self.positions = positions
        self.position_keys = {k: [p for p, _leg in v] for k, v in positions.items()}
        self.dates = dates
        self.entity_dates = entity_dates
        self.values = values
        self.value_keys = {k: [t[0] for t in v] for k, v in values.items()}
        self.base = base
        self.base_keys = {k: [t[0] for t in v] for k, v in base.items()}
        self.base_currencies = sorted({currency for _out, currency, _day in base})

    def nearest(
        self, single: SecurityLeg, limit: int, window: int, *, same_entity: bool
    ) -> list[SecurityLeg]:
        """C(s): the first ``limit`` legs of the other side within ``window`` days, by row
        distance (same file and sheet), then days, then row order or id."""
        other = not single.out
        sign = 1 if single.out else -1
        days = [single.trade_date + timedelta(days=sign * i) for i in range(window + 1)]
        found: list[SecurityLeg] = []
        seen: set[MatchSideRef] = set()
        if same_entity and single.order is not None:
            near: list[tuple[int, int, int, SecurityLeg]] = []
            sheet = (single.order[0], single.order[1])
            here = single.order[2]
            for gap, day in enumerate(days):
                key = (other, single.institution_id, day.toordinal(), sheet)
                bucket = self.positions.get(key)
                if not bucket:
                    continue
                at = bisect_left(self.position_keys[key], here)
                for position, leg in bucket[max(0, at - limit) : at + limit]:
                    near.append((abs(position - here), gap, position, leg))
            near.sort(key=lambda t: t[:3])
            for *_rest, leg in near[:limit]:
                found.append(leg)
                seen.add(leg.ref)
        if len(found) >= limit:
            return found
        for day in days:
            group = (
                self.entity_dates.get((other, single.institution_id, day))
                if same_entity
                else self.dates.get((other, day))
            )
            for leg in group or ():
                if leg.ref not in seen:
                    found.append(leg)
                    seen.add(leg.ref)
                    if len(found) >= limit:
                        return found
        return found


def candidates_for(
    single: SecurityLeg,
    legs: Sequence[SecurityLeg],
    *,
    limit: int = GROUP_MANUAL_CANDIDATES,
) -> Sequence[SecurityLeg]:
    """What "Componer a mano" offers: the nearest legs of the same entity within 31 days, with no
    filter by value (6.8.8)."""
    others = [x for x in legs if x.ref != single.ref]
    return _Index(others).nearest(
        single, max(0, min(limit, GROUP_MANUAL_CANDIDATES)), GROUP_MAX_DAYS, same_entity=True
    )


# --------------------------------------------------------------------------- the search


class _OverGlobal(Exception):
    """``GROUP_NODE_BUDGET`` ran out."""


class _OverLeg(Exception):
    """``GROUP_NODE_BUDGET_LEG`` ran out for the current single leg."""


class _Counter:
    __slots__ = ("leg", "total")

    def __init__(self) -> None:
        self.total = 0
        self.leg = 0

    def tick(self) -> None:
        if self.total >= GROUP_NODE_BUDGET:
            raise _OverGlobal
        if self.leg >= GROUP_NODE_BUDGET_LEG:
            raise _OverLeg
        self.total += 1
        self.leg += 1


@dataclass(slots=True)
class _Outcome:
    chosen: GroupProposal | None = None
    options: tuple[GroupProposal, ...] = ()
    limited_refs: frozenset[MatchSideRef] = frozenset()
    limited: bool = False
    ambiguous: bool = False


class _Search:
    def __init__(
        self,
        index: _Index,
        dismissed: AbstractSet[str],
        dismissed_keys: AbstractSet[tuple[str, MatchSideRef, frozenset[MatchSideRef]]],
        counter: _Counter,
        base_currency: str,
    ) -> None:
        self.index = index
        self.dismissed = dismissed
        self.dismissed_keys = dismissed_keys
        self.counter = counter
        self.base_currency = base_currency

    def relation(self, single: SecurityLeg, many: Sequence[SecurityLeg]) -> GroupProposal | None:
        found = group_relation(single, many, base_currency=self.base_currency)
        if isinstance(found, str) or self.is_dismissed(found.key):
            return None
        return found

    def is_dismissed(self, key: GroupKey) -> bool:
        if key.identity() in self.dismissed_keys:
            return True
        refs = (key.single, *key.many)
        if not self.dismissed or not all(isinstance(r, int) for r in refs):
            return False
        return legs_key(r for r in refs if isinstance(r, int)) in self.dismissed

    def block(self, single: SecurityLeg) -> list[SecurityLeg] | None:
        """B(s): the run of eligible legs of the other side just before (else just after) s."""
        if single.order is None:
            return None
        lot, sheet, here = single.order
        window = _window(single)
        for step in (-1, 1):
            found: list[SecurityLeg] = []
            position = here + step
            while len(found) <= GROUP_MAX_LEGS:
                leg = self.index.rows.get((lot, sheet, position))
                if leg is None or leg.out == single.out or not _dates_ok(single, leg, window):
                    break
                found.append(leg)
                position += step
            if found:
                return found if len(found) <= GROUP_MAX_LEGS else None
        return None

    def _pairs(
        self,
        single: SecurityLeg,
        window: int,
        *,
        cross: bool,
        nearest: Sequence[SecurityLeg],
    ) -> list[tuple[SecurityLeg, GroupProposal]]:
        """The single candidates whose value can fall in a band (6.8.4 step 2); every entry
        examined counts as a node, whether or not it can be paired.

        Order of examination: the legs within a cent, then the rest of the declared band, then
        estimated values; each stage looks at the nearest legs first, then day by day outwards.
        It stops with ``GROUP_SOLUTIONS_MAX`` pairs as good as that stage can give: the leg is
        then ambiguous whatever the rest holds.
        """
        other = not single.out
        sign = 1 if single.out else -1
        start = single.trade_date.toordinal()
        days = [start + sign * gap for gap in range(window + 1)]
        first, last = min(days[0], days[-1]), max(days[0], days[-1])
        wide = max(single.tolerance_pct, GROUP_WIDE_PCT)
        # (values or base index, its keys, the buckets of one day, margin)
        stages: list[tuple[_Ranked, _RankedKeys, tuple[tuple[object, ...], ...], Decimal]] = []
        buckets: tuple[tuple[object, ...], ...]
        if not cross:
            centre = single.value
            for source, margin in (
                ("declared", _CENT if single.value_source == "declared" else None),
                ("declared", None),
                ("estimated", None),
            ):
                if margin is None:
                    loose = source == "estimated" or single.value_source == "estimated"
                    margin = max(
                        single.value * (wide if loose else single.tolerance_pct) / _HUNDRED, _CENT
                    )
                buckets = ((other, single.currency, source),)
                stages.append((self.index.values, self.index.value_keys, buckets, margin))
        else:
            if single.value_base is None:
                return []
            centre = single.value_base
            margin = centre * wide / _HUNDRED
            others = tuple(
                (other, currency)
                for currency in self.index.base_currencies
                if currency != single.currency
            )
            stages.append((self.index.base, self.index.base_keys, others, margin))
        out: list[tuple[SecurityLeg, GroupProposal]] = []
        examined: set[MatchSideRef] = set()
        counts: dict[int, int] = {}  # solutions by rank of class

        def enough() -> bool:
            return bool(counts) and counts[min(counts)] >= GROUP_SOLUTIONS_MAX

        def examine(leg: SecurityLeg) -> None:
            self.counter.tick()  # charged before any reason to leave it out
            if (
                leg.ref in examined
                or not first <= leg.trade_date.toordinal() <= last
                or (leg.currency == single.currency) is cross
            ):
                return
            examined.add(leg.ref)
            found = self.relation(single, (leg,))
            if found is not None:
                out.append((leg, found))
                rank = QUALITY_RANK[found.quality]
                counts[rank] = counts.get(rank, 0) + 1

        for index, index_keys, buckets, margin in stages:
            low_value, high_value = centre - margin, centre + margin
            for leg in nearest:
                value = leg.value_base if cross else leg.value
                if value is not None and low_value <= value <= high_value:
                    examine(leg)
            for day in days:
                for bucket in buckets:
                    key = (*bucket, day)
                    keys = index_keys.get(key)
                    if keys is None:
                        continue
                    ranked = index[key]
                    for i in range(bisect_left(keys, low_value), bisect_right(keys, high_value)):
                        if enough():
                            return out
                        examine(ranked[i][1])
        return out

    def _subsets(
        self,
        single: SecurityLeg,
        candidates: Sequence[SecurityLeg],
        band: GroupQuality,
        room: int,
    ) -> list[GroupProposal]:
        """Subsets of 2 to 12 candidates whose sum falls in the band, depth first (step 3).
        ``candidates`` come in C(s) order, which is the order of the legs of a group."""
        cross = band == "cross"
        if cross:
            if single.value_base is None:
                return []
            target = single.value_base
            usable = [(c.value_base, i) for i, c in enumerate(candidates) if c.value_base]
        else:
            target = single.value
            usable = [
                (c.value, i)
                for i, c in enumerate(candidates)
                if c.currency == single.currency
                and (band == "estimated" or c.value_source == "declared")
            ]
        if (band in ("exact", "near") and single.value_source != "declared") or len(usable) < 2:
            return []
        if (  # an estimated class needs at least one estimated value
            band == "estimated"
            and single.value_source == "declared"
            and all(candidates[i].value_source == "declared" for _v, i in usable)
        ):
            return []
        if band == "exact":
            margin = _CENT * GROUP_MAX_LEGS
        elif band == "near":
            margin = target * single.tolerance_pct / _HUNDRED
        else:
            margin = target * max(single.tolerance_pct, GROUP_WIDE_PCT) / _HUNDRED
        low, high = target - margin, target + margin
        usable.sort(key=lambda t: (-t[0], t[1]))
        suffix = [_ZERO] * (len(usable) + 1)
        for j in range(len(usable) - 1, -1, -1):
            suffix[j] = suffix[j + 1] + usable[j][0]
        found: list[GroupProposal] = []
        picked: list[int] = []

        def visit(start: int, total: Decimal) -> None:
            for j in range(start, len(usable)):
                if len(found) >= room:
                    return
                value, at = usable[j]
                if total + suffix[j] < low:
                    return  # not even every remaining leg reaches the band
                reached = total + value
                if reached > high:
                    continue
                self.counter.tick()
                picked.append(at)
                if len(picked) >= 2 and reached >= low:
                    group = self.relation(single, [candidates[i] for i in sorted(picked)])
                    if group is not None and group.quality == band:
                        found.append(group)
                if len(picked) < GROUP_MAX_LEGS:
                    visit(j + 1, reached)
                picked.pop()

        visit(0, _ZERO)
        return found

    def run(self, single: SecurityLeg) -> _Outcome:
        """The steps of 6.8.4 for one single leg. ``single`` out: 1 to N; in: N to 1 (>= 2)."""
        self.counter.leg = 0
        many_only = not single.out
        block = self.block(single)
        block_group: GroupProposal | None = None
        if block is not None and not (many_only and len(block) < 2):
            window = _window(single)
            ordered = sorted(block, key=lambda x: _rank(single, x, window))
            block_group = self.relation(single, ordered)
        if block_group is not None and block_group.quality == "exact":
            return _Outcome(chosen=replace(block_group, by_row_order=True))
        seen: set[MatchSideRef] = set()
        try:
            solutions = self._solve(single, seen)
        except _OverLeg:
            if block_group is not None:
                return _Outcome(chosen=replace(block_group, by_row_order=True))
            return _Outcome(ambiguous=True, limited=True, limited_refs=frozenset(seen))
        wanted = None if block_group is None else block_group.key.identity()
        if block_group is not None and all(g.key.identity() != wanted for g, _k in solutions):
            solutions.append((block_group, (-1,)))  # the block is a solution in its own right
        if not solutions:
            return _Outcome()
        best = min(QUALITY_RANK[g.quality] for g, _k in solutions)
        top = [(g, k) for g, k in solutions if QUALITY_RANK[g.quality] == best]
        if block_group is not None and any(g.key.identity() == wanted for g, _k in top):
            return _Outcome(chosen=replace(block_group, by_row_order=True))
        if block_group is None and len(top) == 1:
            return _Outcome(chosen=top[0][0])
        # ambiguous: the block first, then by class, difference and C(s) order
        rest = sorted(
            ((QUALITY_RANK[g.quality], abs(g.residual), order, g) for g, order in top),
            key=lambda t: t[:3],
        )
        options = [g for *_x, g in rest]
        if block_group is not None:
            options.insert(0, replace(block_group, by_row_order=True))
        return _Outcome(ambiguous=True, options=tuple(options[:AMBIGUOUS_SHOWN]))

    def _solve(
        self,
        single: SecurityLeg,
        seen: set[MatchSideRef],
    ) -> list[tuple[GroupProposal, tuple[int, ...]]]:
        """The solutions of the best bands, each with its order in C(s)."""
        window = _window(single)
        candidates = self.index.nearest(single, GROUP_CANDIDATES_MAX, window, same_entity=True)
        seen.update(c.ref for c in candidates)
        rank_of: dict[MatchSideRef, int] = {c.ref: i for i, c in enumerate(candidates)}
        solutions: dict[tuple[str, MatchSideRef, frozenset[MatchSideRef]], GroupProposal] = {}
        keys: dict[tuple[str, MatchSideRef, frozenset[MatchSideRef]], tuple[int, ...]] = {}

        def add(group: GroupProposal, order: tuple[int, ...]) -> None:
            identity = group.key.identity()
            if identity not in solutions:
                solutions[identity] = group
                keys[identity] = order

        def add_pairs(cross: bool) -> None:
            found = self._pairs(single, window, cross=cross, nearest=candidates)
            found.sort(key=lambda t: _rank(single, t[0], window))
            for position, (leg, group) in enumerate(found):
                seen.add(leg.ref)
                add(group, (rank_of.get(leg.ref, GROUP_CANDIDATES_MAX + position),))

        def add_subsets(band: GroupQuality) -> None:
            for group in self._subsets(single, candidates, band, GROUP_SOLUTIONS_MAX):
                add(group, tuple(sorted(rank_of[r] for r in group.key.many)))

        def has(*bands: str) -> bool:
            return any(g.quality in bands for g in solutions.values())

        if single.out:  # a pair is seen from its exit
            add_pairs(cross=False)
        add_subsets("exact")
        if not has("exact"):
            add_subsets("near")
            if not has("near"):
                add_subsets("estimated")
        if not solutions or all(g.quality == "cross" for g in solutions.values()):
            if single.out:
                add_pairs(cross=True)
            add_subsets("cross")
        return [(g, keys[k]) for k, g in solutions.items()]


def _rank(single: SecurityLeg, leg: SecurityLeg, window: int) -> tuple[object, ...]:
    """The order of C(s) for one leg."""
    sheet = _file_key(single)
    if single.order is not None and leg.order is not None and _file_key(leg) == sheet:
        distance = (0, abs(leg.order[2] - single.order[2]))
    else:
        distance = (1, 0)
    return (distance, abs((leg.trade_date - single.trade_date).days), _leg_order(leg))


def find_transfer_groups(
    legs: Sequence[SecurityLeg],
    *,
    dismissed: AbstractSet[str] = frozenset(),
    dismissed_keys: AbstractSet[GroupKey] = frozenset(),
    taken: AbstractSet[MatchSideRef] = frozenset(),
    require_file_side: bool = False,
    base_currency: str = "",
) -> GroupResult:
    """Propose the groups of ``legs`` (6.8.4).

    ``dismissed``: ``legs_key`` of dismissed groups of stored movements; ``dismissed_keys``:
    dismissals of the batch; ``taken``: legs of accepted decisions; ``require_file_side``: only
    groups with a row of the file are reported (stored ones still count for ambiguity).
    ``base_currency``: named in ``compare_currency`` of the groups compared across currencies.
    """
    live = sorted((x for x in legs if x.ref not in taken), key=lambda x: ref_order(x.ref))
    by_ref = {x.ref: x for x in live}
    counter = _Counter()
    search = _Search(
        _Index(live),
        dismissed,
        frozenset(k.identity() for k in dismissed_keys),
        counter,
        base_currency,
    )
    ordered = sorted(live, key=lambda x: (x.trade_date, _leg_order(x), ref_order(x.ref)))
    outcomes: dict[MatchSideRef, _Outcome] = {}
    try:
        for leg in ordered:
            if leg.out:
                outcomes[leg.ref] = search.run(leg)
        used: set[MatchSideRef] = set()
        for outcome in outcomes.values():
            for group in _groups_of(outcome):
                used.update(group.key.many)
        for leg in ordered:
            if not leg.out and leg.ref not in used:
                outcomes[leg.ref] = search.run(leg)
    except _OverGlobal:
        return GroupResult((), (), True, counter.total)
    _settle(outcomes)

    def visible(group: GroupProposal) -> bool:
        if not require_file_side:
            return True
        return any(isinstance(r, SourceRef) for r in (group.key.single, *group.key.many))

    proposals: list[GroupProposal] = []
    ambiguous: list[AmbiguousSingle] = []
    for ref, outcome in outcomes.items():
        if outcome.chosen is not None:
            if visible(outcome.chosen):
                proposals.append(outcome.chosen)
        elif outcome.ambiguous:
            options = tuple(g for g in outcome.options if visible(g))
            own = not require_file_side or isinstance(by_ref[ref].ref, SourceRef)
            if options or (outcome.limited and own):
                ambiguous.append(AmbiguousSingle(ref, options, outcome.limited))
    return GroupResult(tuple(proposals), tuple(ambiguous), False, counter.total)


def _groups_of(outcome: _Outcome) -> Sequence[GroupProposal]:
    return (outcome.chosen,) if outcome.chosen is not None else outcome.options


def _legs_of(group: GroupProposal) -> tuple[MatchSideRef, ...]:
    return (group.key.single, *group.key.many)


def _settle(outcomes: dict[MatchSideRef, _Outcome]) -> None:
    """Conflicts between single legs (6.8.4, "Orden global y conflictos")."""

    def demote(ref: MatchSideRef) -> Sequence[GroupProposal]:
        outcome = outcomes[ref]
        chosen = outcome.chosen
        if chosen is None:  # pragma: no cover - only chosen outcomes are demoted
            return ()
        outcome.chosen, outcome.options, outcome.ambiguous = None, (chosen,), True
        return outcome.options

    # a leg in the chosen group of two single legs makes both ambiguous
    owners: dict[MatchSideRef, list[MatchSideRef]] = defaultdict(list)
    for ref, outcome in outcomes.items():
        if outcome.chosen is not None:
            for leg in _legs_of(outcome.chosen):
                owners[leg].append(ref)
    clashing = {ref for refs in owners.values() if len(refs) > 1 for ref in refs}
    for ref in clashing:
        demote(ref)
    # a choice not made by the order of the file also needs mutual uniqueness
    weak: dict[MatchSideRef, list[MatchSideRef]] = defaultdict(list)
    for ref, outcome in outcomes.items():
        if outcome.chosen is not None and not outcome.chosen.by_row_order:
            for leg in _legs_of(outcome.chosen):
                weak[leg].append(ref)
    queue: list[MatchSideRef] = []
    for outcome in outcomes.values():
        if outcome.ambiguous:
            queue.extend(outcome.limited_refs)
            for group in outcome.options:
                queue.extend(_legs_of(group))
    while queue:
        leg = queue.pop()
        for ref in weak.pop(leg, ()):
            if outcomes[ref].chosen is not None:
                for group in demote(ref):
                    queue.extend(_legs_of(group))
