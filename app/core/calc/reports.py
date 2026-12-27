"""Income and expense reports (SPEC 5.11, 5.12): pure, no database, no network, no texts.

Categories are ids and groups are keys; `app/reports/service.py` adds names and links. Each
figure is Σ weight × contribution of the movements of its cell, with 34 digits, **not**
quantized. Percentages and rates are fractions. Import `app.core.calc.reports`.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from typing import Final, Literal

from app.core.calc.cashflow import add_months, month_end, month_start
from app.core.calc.engine import Calculator
from app.core.calc.model import CategoryInfo, CountedRow, Direction, GroupKey
from app.core.calc.networth import NetWorthPoint
from app.core.calc.numeric import ZERO, calc_context, in_calc_context
from app.core.calc.recurring import MonthlyGroups, group_of
from app.core.types import Money, Scope, ScopeKind

MAX_RANGE_DAYS: Final = 3_660
MAX_SERIES_MONTHS: Final = 120
MAX_HEATMAP_MONTHS: Final = 24
SANKEY_MAX_NODES: Final = 12
RANKING_LIMIT: Final = 20

CompareMode = Literal["none", "prev", "prev_year", "avg12"]
PeriodKind = Literal["month", "quarter", "year", "last12", "range"]
LabelKind = Literal["category", "uncategorized", "refund", "savings", "deficit", "others"]
SIDES: Final[tuple[Direction, ...]] = ("income", "expense")


class ReportError(ValueError):
    """Invalid report parameters. Closed `code`; no amounts or texts."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class ReportFilter:
    start: date
    end: date
    weights: Mapping[int, Decimal]  # account_id -> w (5.11); absent accounts do not count
    categories: frozenset[int] | None  # None = all; already expanded with their children
    include_uncategorized: bool
    without_extraordinary: bool = False  # «Without extraordinary movements» (16.2.6)


@dataclass(frozen=True)
class SetAside:
    """What that switch leaves out of one side."""

    value: Money
    movement_ids: frozenset[int]
    category_ids: frozenset[int | None]


# ---------------------------------------------------------------- periods


_MONTH = re.compile(r"([0-9]{4})-(0[1-9]|1[0-2])")
_QUARTER = re.compile(r"([0-9]{4})-q([1-4])")
_YEAR = re.compile(r"[0-9]{4}")
_MIN_YEAR, _MAX_YEAR = 1900, 2200


def _year(value: int) -> int:
    if not _MIN_YEAR <= value <= _MAX_YEAR:
        raise ReportError("E_REPORT_PERIOD")
    return value


def period_bounds(
    kind: PeriodKind,
    ref: str | None,
    start: date | None,
    end: date | None,
    today: date,
) -> tuple[date, date]:
    """[start, end], both included (SPEC 5.11 «Periodo»)."""
    if kind == "range":
        if ref is not None or start is None or end is None:
            raise ReportError("E_REPORT_PERIOD")
        if not (date(_MIN_YEAR, 1, 1) <= start and end <= date(_MAX_YEAR, 12, 31)):
            raise ReportError("E_REPORT_RANGE")
        if start > end or (end - start).days + 1 > MAX_RANGE_DAYS:
            raise ReportError("E_REPORT_RANGE")
        return start, end
    if start is not None or end is not None:
        raise ReportError("E_REPORT_PERIOD")
    if kind in ("month", "last12"):
        if ref is None:
            last = month_start(today)
            if kind == "last12":
                last = add_months(last, -1)
        else:
            found = _MONTH.fullmatch(ref)
            if found is None:
                raise ReportError("E_REPORT_PERIOD")
            last = date(_year(int(found[1])), int(found[2]), 1)
        first = last if kind == "month" else add_months(last, -11)
        return first, month_end(last)
    if kind == "quarter":
        if ref is None:
            year, quarter = today.year, (today.month - 1) // 3 + 1
        else:
            found = _QUARTER.fullmatch(ref)
            if found is None:
                raise ReportError("E_REPORT_PERIOD")
            year, quarter = _year(int(found[1])), int(found[2])
        first = date(year, 3 * quarter - 2, 1)
        return first, month_end(add_months(first, 2))
    if kind == "year":
        if ref is None:
            year = today.year
        elif _YEAR.fullmatch(ref):
            year = _year(int(ref))
        else:
            raise ReportError("E_REPORT_PERIOD")
        return date(year, 1, 1), date(year, 12, 31)
    raise ReportError("E_REPORT_PERIOD")


def months_of(start: date, end: date) -> list[date]:
    """First day of every month touched by [start, end]."""
    out: list[date] = []
    current = month_start(start)
    while current <= end:
        out.append(current)
        current = add_months(current, 1)
    return out


_PERIOD_MONTHS: Final = {"month": 1, "quarter": 3, "year": 12, "last12": 12}


def reference_period(
    kind: PeriodKind, start: date, end: date, mode: CompareMode
) -> tuple[date, date, int] | None:
    """(start, end, factor) of the reference; factor = months of the period for `avg12` (whose
    window is the 12 complete months before `start`), 1 otherwise. None: there is none."""
    if mode == "none":
        return None
    if kind == "range":
        if mode == "avg12":
            return None
        if mode == "prev":
            days = (end - start).days + 1
            return start - timedelta(days=days), start - timedelta(days=1), 1
        return add_months(start, -12), add_months(end, -12), 1
    months = _PERIOD_MONTHS[kind]
    if mode == "avg12":
        return add_months(start, -12), start - timedelta(days=1), months
    back = months if mode == "prev" else 12
    return add_months(start, -back), month_end(add_months(month_start(end), -back)), 1


# ---------------------------------------------------------------- results


@dataclass(frozen=True)
class BreakdownRow:
    category_id: int | None
    level: int
    value: Money
    pct: Decimal | None
    ref: Money | None
    diff: Money | None
    diff_pct: Decimal | None
    children: tuple[BreakdownRow, ...] = ()


@dataclass(frozen=True)
class BreakdownSide:
    total: Money
    rows: tuple[BreakdownRow, ...]
    ref: Money | None
    diff: Money | None
    diff_pct: Decimal | None


@dataclass(frozen=True)
class Breakdown:
    income: BreakdownSide
    expense: BreakdownSide
    savings: Money
    savings_rate: Decimal | None
    compare: CompareMode
    ref_start: date | None
    ref_end: date | None


@dataclass(frozen=True)
class SeriesPoint:
    month: date
    value: Money
    ma3: Money | None


@dataclass(frozen=True)
class Extreme:
    month: date
    value: Money


@dataclass(frozen=True)
class CategorySeries:
    category_id: int
    side: Direction
    points: tuple[SeriesPoint, ...]
    total: Money
    mean: Money
    max: Extreme
    min: Extreme
    ytd: Money


@dataclass(frozen=True)
class CompareRow:
    category_id: int | None
    value: Money
    ref: Money | None
    diff: Money | None
    diff_pct: Decimal | None


@dataclass(frozen=True)
class Comparison:
    mode: CompareMode
    ref_start: date | None
    ref_end: date | None
    income: tuple[CompareRow, ...]
    expense: tuple[CompareRow, ...]
    totals: Mapping[str, CompareRow]  # income, expense, savings


@dataclass(frozen=True)
class FlowNode:
    key: str
    label_kind: LabelKind
    category_id: int | None
    value: Money
    side: Direction | None = None  # of the movements behind the node (None: derived node)


@dataclass(frozen=True)
class Flow:
    left: tuple[FlowNode, ...]
    right: tuple[FlowNode, ...]
    total: Money


@dataclass(frozen=True)
class HeatCell:
    value: Money
    heat: int


@dataclass(frozen=True)
class HeatRow:
    category_id: int | None
    cells: tuple[HeatCell, ...]
    total: Money


@dataclass(frozen=True)
class Heatmap:
    months: tuple[date, ...]
    rows: tuple[HeatRow, ...]
    col_totals: tuple[Money, ...]
    total: Money


@dataclass(frozen=True)
class RankRow:
    key: str | None  # counterparty or description key; None = neither
    count: int
    value: Money
    pct: Decimal | None
    movement_ids: tuple[int, ...]  # by (date, id)
    # 16.2.7: set when the row joins texts that the exact one keeps apart.
    text_key: str | None = None
    group_id: int | None = None


@dataclass(frozen=True)
class Ranking:
    rows: tuple[RankRow, ...]
    others_count: int
    others_value: Money
    others_pct: Decimal | None
    total: Money


@dataclass(frozen=True)
class RatePoint:
    month: date
    income: Money
    expense: Money
    savings: Money
    rate: Decimal | None
    rate_12m: Decimal | None


@dataclass(frozen=True)
class FixedGroup:
    group: GroupKey | None  # None: fixed only because it is linked to a recurring planned item
    movement_ids: tuple[int, ...]
    value: Money


@dataclass(frozen=True)
class FixedVariablePoint:
    month: date
    fixed: Money
    variable: Money
    total: Money
    groups: tuple[FixedGroup, ...]


# ---------------------------------------------------------------- helpers


def _ratio(value: Money | None, total: Money | None) -> Decimal | None:
    if value is None or total is None or total <= 0:
        return None
    return value / total


def _diff(value: Money, ref: Money | None) -> tuple[Money | None, Decimal | None]:
    if ref is None:
        return None, None
    diff = value - ref
    return diff, diff / abs(ref) if ref != 0 else None


def heaviest_month(points: Sequence[RatePoint]) -> RatePoint | None:
    """The month that pulls the rate of these months (the last twelve) furthest: the one whose
    savings are furthest from what its income would have saved at the rate of them all."""
    window = [p for p in points[-12:] if p.income != 0 or p.expense != 0]
    with calc_context():
        income = sum((p.income for p in window), ZERO)
        if income <= 0:
            return None
        rate = sum((p.savings for p in window), ZERO) / income
        return max(window, key=lambda p: (abs(p.savings - p.income * rate), p.month))


def heat_class(value: Money, max_value: Money) -> int:
    """0 when `value` <= 0, else ⌈9 × value / max⌉ (1 to 9)."""
    if value <= 0 or max_value <= 0:
        return 0
    return min(9, int((9 * value / max_value).to_integral_value(rounding=ROUND_CEILING)))


Key = tuple[Direction, int | None]  # (side, category id of the movement)


class ReportCalculator:
    """The reports of SPEC 5.11 and 5.12 over the counted movements."""

    def __init__(
        self,
        rows: Sequence[CountedRow],
        categories: Mapping[int, CategoryInfo],
        first_month: date | None,
    ) -> None:
        self._rows = tuple(sorted(rows, key=lambda r: (r.on, r.movement_id)))
        self._categories = dict(categories)
        self._first = None if first_month is None else month_start(first_month)
        self._by_month: dict[date, list[CountedRow]] = defaultdict(list)
        for r in self._rows:
            self._by_month[month_start(r.on)].append(r)

    # ------------------------------------------------------------ selection

    def _top(self, category_id: int | None) -> int | None:
        if category_id is None:
            return None
        parent = self._categories[category_id].parent_id
        return category_id if parent is None else parent

    def _selected(
        self, f: ReportFilter, start: date, end: date
    ) -> Iterable[tuple[CountedRow, Decimal]]:
        """(row, weighted value) of the filter within [start, end]."""
        if start > end:
            return
        month = month_start(start)
        while month <= end:
            for r in self._by_month.get(month, ()):
                if not start <= r.on <= end or (f.without_extraordinary and r.extraordinary):
                    continue
                weight = f.weights.get(r.account_id)
                if weight is None or weight == 0:
                    continue
                if r.category_id is None:
                    if not f.include_uncategorized:
                        continue
                elif f.categories is not None and r.category_id not in f.categories:
                    continue
                yield r, weight * r.value
            month = add_months(month, 1)

    @in_calc_context
    def set_aside(self, f: ReportFilter, start: date, end: date) -> dict[Direction, SetAside]:
        """The extraordinary movements the filter would count in [start, end], by side."""
        values: dict[Direction, Money] = dict.fromkeys(SIDES, ZERO)
        ids: dict[Direction, set[int]] = {side: set() for side in SIDES}
        categories: dict[Direction, set[int | None]] = {side: set() for side in SIDES}
        for r, value in self._selected(replace(f, without_extraordinary=False), start, end):
            if r.extraordinary:
                values[r.side] += value
                ids[r.side].add(r.movement_id)
                categories[r.side].add(r.category_id)
        return {
            side: SetAside(values[side], frozenset(ids[side]), frozenset(categories[side]))
            for side in SIDES
        }

    def _sums(self, f: ReportFilter, start: date, end: date) -> dict[Key, Money]:
        out: dict[Key, Money] = defaultdict(lambda: ZERO)
        for r, value in self._selected(f, start, end):
            out[(r.side, r.category_id)] += value
        return dict(out)

    def _rollup(self, sums: Mapping[Key, Money]) -> dict[Key, Money]:
        """By first-level category (a child adds to its parent)."""
        out: dict[Key, Money] = defaultdict(lambda: ZERO)
        for (side, cid), value in sums.items():
            out[(side, self._top(cid))] += value
        return dict(out)

    def _reference(
        self, f: ReportFilter, mode: CompareMode, kind: PeriodKind
    ) -> tuple[date, date, dict[Key, Money] | None] | None:
        """(start, end, sums of the reference) — sums None when it cannot be computed."""
        found = reference_period(kind, f.start, f.end, mode)
        if found is None:
            return None
        start, end, factor = found
        if mode != "avg12":
            return start, end, self._sums(f, start, end)
        if self._first is None or self._first > start:
            return start, end, None
        sums = self._sums(f, start, end)
        return start, end, {k: v * factor / Decimal(12) for k, v in sums.items()}

    # ------------------------------------------------------------ breakdown

    @in_calc_context
    def breakdown(
        self, f: ReportFilter, *, compare: CompareMode = "none", kind: PeriodKind = "month"
    ) -> Breakdown:
        sums = self._sums(f, f.start, f.end)
        reference = self._reference(f, compare, kind)
        ref = None if reference is None else reference[2]
        sides = {side: self._side(side, sums, ref) for side in SIDES}
        income, expense = sides["income"].total, sides["expense"].total
        savings = income - expense
        return Breakdown(
            income=sides["income"],
            expense=sides["expense"],
            savings=savings,
            savings_rate=savings / income if income > 0 else None,
            compare=compare,
            ref_start=None if reference is None else reference[0],
            ref_end=None if reference is None else reference[1],
        )

    def _side(
        self, side: Direction, sums: Mapping[Key, Money], ref: Mapping[Key, Money] | None
    ) -> BreakdownSide:
        leaves = {cid: v for (s, cid), v in sums.items() if s == side}
        ref_leaves = None if ref is None else {c: v for (s, c), v in ref.items() if s == side}
        total = sum(leaves.values(), ZERO)
        ref_total = None if ref_leaves is None else sum(ref_leaves.values(), ZERO)
        present = set(leaves) | set(ref_leaves or ())
        tree: dict[int | None, list[int | None]] = defaultdict(list)
        for cid in present:
            tree[self._top(cid)].append(cid)

        def row(
            cid: int | None,
            members: Sequence[int | None],
            level: int,
            children: tuple[BreakdownRow, ...],
        ) -> BreakdownRow:
            value = sum((leaves.get(c, ZERO) for c in members), ZERO)
            reference = (
                None
                if ref_leaves is None
                else sum((ref_leaves.get(c, ZERO) for c in members), ZERO)
            )
            diff, diff_pct = _diff(value, reference)
            return BreakdownRow(
                cid, level, value, _ratio(value, total), reference, diff, diff_pct, children
            )

        def order(r: BreakdownRow) -> tuple[Decimal, bool, int]:
            return -r.value, r.category_id is None, r.category_id or 0

        rows = []
        for top, members in tree.items():
            children = tuple(sorted((row(c, [c], 2, ()) for c in members if c != top), key=order))
            rows.append(row(top, members, 1, children))
        rows.sort(key=order)
        diff, diff_pct = _diff(total, ref_total)
        return BreakdownSide(total, tuple(rows), ref_total, diff, diff_pct)

    # ------------------------------------------------------------ one category

    @in_calc_context
    def category_series(self, f: ReportFilter, category_id: int) -> CategorySeries:
        info = self._categories[category_id]
        side: Direction = "income" if info.kind == "income" else "expense"
        members = frozenset(
            cid for cid, c in self._categories.items() if category_id in (cid, c.parent_id)
        )
        only = replace(f, categories=members, include_uncategorized=False)
        months = months_of(f.start, f.end)
        if len(months) == 1:
            months = [add_months(months[0], -k) for k in range(11, -1, -1)]
        if len(months) > MAX_SERIES_MONTHS:
            raise ReportError("E_REPORT_RANGE")
        values: dict[date, Money] = {}

        def value_of(month: date) -> Money:
            if month not in values:
                values[month] = sum(
                    (v for _, v in self._selected(only, month, month_end(month))), ZERO
                )
            return values[month]

        points = []
        for month in months:
            before = add_months(month, -2)
            ma3 = None
            if self._first is not None and before >= self._first:
                ma3 = (value_of(month) + value_of(add_months(month, -1)) + value_of(before)) / 3
            points.append(SeriesPoint(month, value_of(month), ma3))
        total = sum((p.value for p in points), ZERO)
        top = max(points, key=lambda p: p.value)
        low = min(points, key=lambda p: p.value)
        last = months[-1]
        ytd = sum((value_of(date(last.year, m, 1)) for m in range(1, last.month + 1)), ZERO)
        return CategorySeries(
            category_id,
            side,
            tuple(points),
            total,
            total / Decimal(len(points)),
            Extreme(top.month, top.value),
            Extreme(low.month, low.value),
            ytd,
        )

    # ------------------------------------------------------------ comparison

    @in_calc_context
    def compare(self, f: ReportFilter, mode: CompareMode, kind: PeriodKind) -> Comparison:
        current = self._rollup(self._sums(f, f.start, f.end))
        reference = self._reference(f, mode, kind)
        ref = None
        if reference is not None and reference[2] is not None:
            ref = self._rollup(reference[2])

        def entry(cid: int | None, value: Money, ref_value: Money | None) -> CompareRow:
            diff, diff_pct = _diff(value, ref_value)
            return CompareRow(cid, value, ref_value, diff, diff_pct)

        sides: dict[Direction, tuple[CompareRow, ...]] = {}
        totals: dict[str, CompareRow] = {}
        for side in SIDES:
            keys = {k for k in set(current) | set(ref or ()) if k[0] == side}
            rows = [
                entry(k[1], current.get(k, ZERO), None if ref is None else ref.get(k, ZERO))
                for k in keys
            ]
            rows.sort(
                key=lambda r: (
                    -(r.diff if r.diff is not None else r.value),
                    r.category_id is None,
                    r.category_id or 0,
                )
            )
            sides[side] = tuple(rows)
            totals[side] = entry(
                None,
                sum((r.value for r in rows), ZERO),
                None if ref is None else sum((r.ref or ZERO for r in rows), ZERO),
            )
        savings_ref = None
        if ref is not None:
            savings_ref = (totals["income"].ref or ZERO) - (totals["expense"].ref or ZERO)
        totals["savings"] = entry(
            None, totals["income"].value - totals["expense"].value, savings_ref
        )
        return Comparison(
            mode,
            None if reference is None else reference[0],
            None if reference is None else reference[1],
            sides["income"],
            sides["expense"],
            totals,
        )

    # ------------------------------------------------------------ flow (Sankey)

    @in_calc_context
    def flow(self, f: ReportFilter) -> Flow:
        """Left and right add up to the same figure: savings or deficit closes the gap."""
        sums = self._rollup(self._sums(f, f.start, f.end))
        left: list[FlowNode] = []
        right: list[FlowNode] = []
        income = expense = ZERO
        for (side, cid), value in sums.items():
            if side == "income":
                income += value
            else:
                expense += value
            if value == 0:
                continue
            forward = value > 0
            label: LabelKind = "uncategorized" if cid is None else "category"
            if side == "expense" and not forward:
                label = "refund"
            node = FlowNode(
                f"{side}:{'none' if cid is None else cid}", label, cid, abs(value), side
            )
            (
                (left if forward else right) if side == "income" else (right if forward else left)
            ).append(node)
        savings = income - expense
        closing_left = closing_right = None
        if savings > 0:
            closing_right = FlowNode("savings", "savings", None, savings)
        elif savings < 0:
            closing_left = FlowNode("deficit", "deficit", None, -savings)

        def trim(
            nodes: list[FlowNode], closing: FlowNode | None, name: str
        ) -> tuple[FlowNode, ...]:
            nodes.sort(key=lambda n: (-n.value, n.category_id is None, n.category_id or 0, n.key))
            room = SANKEY_MAX_NODES - (0 if closing is None else 1)
            if len(nodes) > room:
                rest = sum((n.value for n in nodes[room - 1 :]), ZERO)
                nodes = [*nodes[: room - 1], FlowNode(f"others:{name}", "others", None, rest)]
            return tuple(nodes if closing is None else [*nodes, closing])

        left_nodes = trim(left, closing_left, "left")
        right_nodes = trim(right, closing_right, "right")
        return Flow(left_nodes, right_nodes, sum((n.value for n in left_nodes), ZERO))

    # ------------------------------------------------------------ heat map

    @in_calc_context
    def heatmap(self, f: ReportFilter, side: Direction) -> Heatmap:
        months = months_of(f.start, f.end)
        if len(months) == 1:
            months = [add_months(months[0], -k) for k in range(11, -1, -1)]
        if len(months) > MAX_HEATMAP_MONTHS:
            raise ReportError("E_REPORT_RANGE")
        columns: list[dict[int | None, Money]] = []
        for month in months:
            found = self._rollup(self._sums(f, month, month_end(month)))
            columns.append({cid: v for (s, cid), v in found.items() if s == side})
        keys = {cid for column in columns for cid, v in column.items() if v != 0}
        maximum = max((v for column in columns for v in column.values()), default=ZERO)
        rows = []
        for cid in keys:
            values = [column.get(cid, ZERO) for column in columns]
            rows.append(
                HeatRow(
                    cid,
                    tuple(HeatCell(v, heat_class(v, maximum)) for v in values),
                    sum(values, ZERO),
                )
            )
        rows.sort(key=lambda r: (r.category_id is None, -r.total, r.category_id or 0))
        col_totals = tuple(sum(column.values(), ZERO) for column in columns)
        return Heatmap(tuple(months), tuple(rows), col_totals, sum(col_totals, ZERO))

    # ------------------------------------------------------------ counterparties

    @in_calc_context
    def counterparties(
        self,
        f: ReportFilter,
        side: Direction,
        *,
        limit: int = RANKING_LIMIT,
        groups: Mapping[str, int] | None = None,
    ) -> Ranking:
        """By the exact text; with `groups` (`text_key` -> group id), by the text without numbers
        and references and by the groups of the user (16.2.7)."""
        selected = [(r, v) for r, v in self._selected(f, f.start, f.end) if r.side == side]
        exact = [r.cp_key if r.cp_key is not None else r.desc_key for r, _ in selected]
        keys, joined = (exact, {}) if groups is None else _joined(selected, exact, groups)
        values: dict[str | None, Money] = defaultdict(lambda: ZERO)
        members: dict[str | None, list[int]] = defaultdict(list)
        total = ZERO
        for (r, value), key in zip(selected, keys, strict=True):
            values[key] += value
            members[key].append(r.movement_id)
            total += value
        ranked = sorted(
            (k for k, v in values.items() if v > 0),
            key=lambda k: (-values[k], k is None, k or ""),
        )
        rows = tuple(
            RankRow(
                k,
                len(members[k]),
                values[k],
                _ratio(values[k], total),
                tuple(members[k]),
                *joined.get(k, (None, None)),
            )
            for k in ranked[:limit]
        )
        rest = ranked[limit:]
        others = sum((values[k] for k in rest), ZERO)
        return Ranking(
            rows, sum(len(members[k]) for k in rest), others, _ratio(others, total), total
        )

    # ------------------------------------------------------------ 5.12

    def _income_expense(self, f: ReportFilter, month: date) -> tuple[Money, Money]:
        income = expense = ZERO
        for r, value in self._selected(f, month, month_end(month)):
            if r.side == "income":
                income += value
            else:
                expense += value
        return income, expense

    @in_calc_context
    def savings_rate(self, f: ReportFilter, end_month: date, months: int) -> list[RatePoint]:
        end = month_start(end_month)
        cache: dict[date, tuple[Money, Money]] = {}

        def of(month: date) -> tuple[Money, Money]:
            if month not in cache:
                cache[month] = self._income_expense(f, month)
            return cache[month]

        out = []
        for k in range(months - 1, -1, -1):
            month = add_months(end, -k)
            income, expense = of(month)
            savings = income - expense
            rate_12m = None
            if self._first is not None and add_months(month, -11) >= self._first:
                window = [of(add_months(month, -j)) for j in range(12)]
                total = sum((i for i, _ in window), ZERO)
                saved = total - sum((e for _, e in window), ZERO)
                rate_12m = saved / total if total > 0 else None
            out.append(
                RatePoint(
                    month,
                    income,
                    expense,
                    savings,
                    savings / income if income > 0 else None,
                    rate_12m,
                )
            )
        return out

    @in_calc_context
    def fixed_variable(
        self,
        f: ReportFilter,
        end_month: date,
        months: int,
        *,
        linked_recurring: AbstractSet[int],
    ) -> list[FixedVariablePoint]:
        """Fixed + variable = `expense_m` of 5.10 (the refunds of a fixed group reduce it)."""
        end = month_start(end_month)
        # Only the months that the rule reads: the series and the 3 months before it.
        monthly = MonthlyGroups(
            [
                r
                for j in range(months + 2, -1, -1)
                for r in self._by_month.get(add_months(end, -j), ())
            ]
        )
        out = []
        for k in range(months - 1, -1, -1):
            month = add_months(end, -k)
            spent: list[tuple[CountedRow, Decimal, GroupKey | None]] = []
            for r, value in self._selected(f, month, month_end(month)):
                if r.side == "expense":
                    found = group_of(r)
                    spent.append((r, value, None if found is None else found[1]))
            # Only the groups with movements this month can make something of it fixed.
            among: set[tuple[Direction, GroupKey]] = {
                ("expense", g) for _, _, g in spent if g is not None
            }
            recurring = {key for _, key in monthly.at(month, among)}
            fixed = variable = ZERO
            values: dict[GroupKey | None, Money] = defaultdict(lambda: ZERO)
            members: dict[GroupKey | None, list[int]] = defaultdict(list)
            for r, value, group in spent:
                if (group is not None and group in recurring) or r.movement_id in linked_recurring:
                    fixed += value
                    values[group] += value
                    members[group].append(r.movement_id)
                else:
                    variable += value
            groups = sorted(
                (FixedGroup(g, tuple(members[g]), v) for g, v in values.items()),
                key=lambda g: (-g.value, g.movement_ids),
            )
            out.append(FixedVariablePoint(month, fixed, variable, fixed + variable, tuple(groups)))
        return out


def _joined(
    selected: Sequence[tuple[CountedRow, Decimal]],
    exact: Sequence[str | None],
    groups: Mapping[str, int],
) -> tuple[list[str | None], dict[str | None, tuple[str | None, int | None]]]:
    """The key of each row once texts are joined, and (`text_key`, group id) of the keys that
    are not an exact one. A bucket with one exact text keeps that key: it is the same row."""
    buckets: list[str | None] = []
    found: dict[str, tuple[str | None, int | None]] = {}
    for r, _ in selected:
        if r.text_key is None:  # empty without numbers: not joined
            buckets.append(None)
            continue
        group = groups.get(r.text_key)
        name = f"text:{r.text_key}" if group is None else f"group:{group}"
        found[name] = (r.text_key, None) if group is None else (None, group)
        buckets.append(name)
    texts: dict[str, set[str | None]] = defaultdict(set)
    spread: dict[str | None, set[str | None]] = defaultdict(set)
    for bucket, key in zip(buckets, exact, strict=True):
        spread[key].add(bucket)
        if bucket is not None:
            texts[bucket].add(key)
    keys: list[str | None] = []
    joined: dict[str | None, tuple[str | None, int | None]] = {}
    for bucket, key in zip(buckets, exact, strict=True):
        if bucket is None:
            keys.append(key)
            continue
        alone = next(iter(texts[bucket]))
        if found[bucket][1] is None and len(texts[bucket]) == 1 and len(spread[alone]) == 1:
            keys.append(alone)
        else:
            keys.append(bucket)
            joined[bucket] = found[bucket]
    return keys, joined


ASSET_GROUPS: Mapping[str, str] = {
    "real_estate": "asset_real_estate",
    "vehicle": "asset_vehicle",
    "other": "asset_other",
}


@in_calc_context
def value_by_group(
    calc: Calculator,
    on: date,
    group: Literal["kind", "asset_class"],
    *,
    wealth: NetWorthPoint | None = None,
) -> Mapping[str, Money]:
    """Household value at `on` by `instrument.kind` or asset class; cash and cash pockets are
    `cash` (negative card balances subtract). Σ groups = value of the household (5.12).

    With `wealth` (0.1.0.dev6, the `NetWorthPoint` of the same day, built from the same household
    value) the groups `asset_real_estate`, `asset_vehicle`, `asset_other`, the negative `debt` and
    `advances` (16.3.10: money of others, negative) are added when they are not 0, and
    Σ groups = PN(d) (5.13.6)."""
    out: dict[str, Money] = defaultdict(lambda: ZERO)
    for holding in calc.holdings(Scope(ScopeKind.HOUSEHOLD), on):
        if holding.instrument_id is None:
            key = "cash"
        else:
            info = calc.instruments[holding.instrument_id]
            key = info.kind if group == "kind" else info.asset_class
        out[str(key)] += holding.value_base
    if wealth is not None:
        for asset_class, value in wealth.assets_by_class.items():
            if value != 0:
                out[ASSET_GROUPS[asset_class]] += value
        if wealth.debts != 0:
            out["debt"] -= wealth.debts
        if wealth.advances != 0:
            out["advances"] -= wealth.advances
    return dict(out)
