"""The budget (SPEC 16.3.2 and 16.3.4): the estimate of the next months and the pace of one. Pure,
no database, no network, no clock.

    estimate(c, m) = receipts(c, m) + usual(c) + special(c, m)

per first-level category `c`, side and month `m`, and a contingency for the household. Every
amount is a `Decimal` in the base currency, computed with 34 digits and never quantized. The
budget and the forecast read the same estimate; of a loan, `Receipt.amount` is only the interest
and the fees, and `Receipt.principal` what the forecast also takes from the account.

Import `app.core.calc.budget`.
"""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Final, Literal

from app.core.calc.cashflow import (
    RECURRENCE_MONTHS,
    add_months,
    month_end,
    month_start,
    planned_occurrences,
)
from app.core.calc.extraordinary import EXTRA_MIN, suggest_extraordinary
from app.core.calc.forecast import LINK_MAX_DAYS, RECUR_TOLERANCE
from app.core.calc.model import CategoryInfo, CountedRow, Direction, PlannedItemInfo
from app.core.calc.numeric import ONE, ZERO, in_calc_context
from app.core.calc.planned_links import link_relation
from app.core.calc.recurring import (
    SHIFT_DAYS,
    RecurringSeries,
    SeriesKey,
    day_gap,
    detect_series,
)
from app.core.types import Money

WINDOW_MONTHS: Final = 12
MIN_MONTHS: Final = 3  # fewer: only the receipts are proposed
CURVE_MONTHS: Final = 6  # fewer: provisional, and the usual spending is spread evenly
SPECIAL_YEARS: Final = 2
SPECIAL_OVER: Final = Decimal("1.3")
EXTRA_PAY_OVER: Final = Decimal("0.3")
LATE_DAYS: Final = SHIFT_DAYS  # what has not come this long after its date is not expected
LOAN_AMOUNT_TOL: Final = Decimal("0.01")
WARNING_OVER: Final = Decimal("0.05")  # the screens warn when the closing is over by more
UNLOADED_MONTHS: Final = 2  # as many as may be left out for not being loaded
# two years, what they may go back, and the year the oldest expenses are compared with
HISTORY_MONTHS: Final = 36 + UNLOADED_MONTHS

LoanRef = tuple[int, str, int]  # loan, kind and number of the due
Line = tuple[int | None, Direction]  # first-level category and side
# category or else payer, side and month of the year
AnswerKey = tuple[int | None, str | None, Direction, int]

# ---------------------------------------------------------------- input


@dataclass(frozen=True)
class LoanCharge:
    """An installment or prepayment of a loan, in the base currency."""

    ref: LoanRef
    due: date
    principal: Money
    interest: Money
    fee: Money
    account_id: int | None

    @property
    def total(self) -> Money:
        return self.principal + self.interest + self.fee


@dataclass(frozen=True)
class LoanPaid:
    """The movement that paid a due, by its applied link."""

    ref: LoanRef
    due: date
    on: date
    principal: Money


@dataclass(frozen=True)
class AcceptedAmount:
    """What the user accepted a month for a category (`usual`) or for the contingency."""

    kind: Literal["usual", "contingency"]
    category_id: int | None
    direction: Direction
    amount: Money
    valid_from: date


@dataclass(frozen=True)
class SpecialAnswer:
    """What the user said about a month of the year, of a category or of a payer."""

    category_id: int | None
    group_key: str | None
    direction: Direction
    month_of_year: int
    amount: Money
    accepted: bool  # False: it does not come back
    valid_from: date


@dataclass(frozen=True)
class EstimateInput:
    today: date  # the first month of the estimate is its own
    rows: Sequence[CountedRow]  # with `text_key`; from HISTORY_MONTHS before that month
    first_month: date | None  # of the oldest counted movement
    categories: Mapping[int, CategoryInfo]
    items: Sequence[PlannedItemInfo] = ()  # in the base currency
    # movement -> planned item and date it is linked to
    item_links: Mapping[int, tuple[int, date]] = field(default_factory=dict)
    repeated_items: AbstractSet[int] = frozenset()  # items that repeat the payment of a loan
    loans: Sequence[LoanCharge] = ()  # from the month before the first to the one after the last
    loans_paid: Mapping[int, LoanPaid] = field(default_factory=dict)  # by movement
    interest_category: int | None = None
    fees_category: int | None = None
    groups: Mapping[str, str] = field(default_factory=dict)  # text_key -> key of its group
    not_recurring: AbstractSet[tuple[Direction, SeriesKey, str]] = frozenset()  # with currency
    yearly_categories: AbstractSet[int] = frozenset()  # where one charge may be a yearly one
    ordinary: AbstractSet[int] = frozenset()  # movements the user said are not extraordinary
    months_chosen: Mapping[int, date] = field(default_factory=dict)  # movement -> budget month
    data_until: Mapping[int, date] = field(default_factory=dict)  # by account
    accepted: Sequence[AcceptedAmount] = ()
    specials: Sequence[SpecialAnswer] = ()
    window: int = WINDOW_MONTHS
    months: int = 12


@dataclass(frozen=True)
class PaceInput:
    plan: EstimateInput  # `plan.today` inside `month`, or before it for a month to come
    month: date
    today: date


# ---------------------------------------------------------------- output


@dataclass(frozen=True)
class Receipt:
    """Something with a date: a charge that repeats, a planned item or a due of a loan."""

    source: Literal["series", "planned", "loan"]
    ref: str
    direction: Direction
    category_id: int | None  # as in the movements; the line is that of its first level
    due: date
    amount: Money  # of a loan, the interest or the fee
    principal: Money = ZERO
    account_id: int | None = None
    keys: frozenset[str] = frozenset()  # texts of the movements that pay it
    part: Literal["whole", "fee"] = "whole"


@dataclass(frozen=True)
class PossibleSpecial:
    """A month of the year with more than usual, of a category or of a payer (`group_key`)."""

    category_id: int | None
    group_key: str | None
    direction: Direction
    month_of_year: int
    amount: Money  # what it adds to the usual amount
    state: Literal["possible", "proposed", "accepted"]  # a possible one is a question: not added
    day: int | None = None  # of the month, of a payer


@dataclass(frozen=True)
class EstimateLine:
    category_id: int | None
    direction: Direction
    month: date
    receipts: Money
    usual: Money
    special: Money
    usual_proposed: Money
    accepted: bool  # `usual` is what the user accepted

    @property
    def total(self) -> Money:
        return self.receipts + self.usual + self.special


@dataclass(frozen=True)
class Estimate:
    months: tuple[date, ...]
    lines: tuple[EstimateLine, ...]
    contingency: Money  # each month, proposed
    possible: tuple[PossibleSpecial, ...]
    receipts: tuple[Receipt, ...]
    history_months: int
    provisional: bool
    specials: tuple[PossibleSpecial, ...]  # those that are added
    contingency_by_month: tuple[Money, ...]  # with what the user accepted; as `months`
    contingency_accepted: bool
    unloaded_months: int = 0  # the last ones, left out because an account lacks their end

    @in_calc_context
    def total(self, month: date, direction: Direction) -> Money:
        """All the categories, what has none and, of the expenses, the contingency."""
        out = sum(
            (x.total for x in self.lines if x.month == month and x.direction == direction), ZERO
        )
        if direction == "expense":
            out += self.contingency_by_month[self.months.index(month)]
        return out

    @in_calc_context
    def principal(self, month: date) -> Money:
        """What the loans take from the account that is not an expense."""
        return sum((r.principal for r in self.receipts if month_start(r.due) == month), ZERO)


@dataclass(frozen=True)
class PaceLine:
    category_id: int | None
    direction: Direction
    spent: Money
    budget: Money
    normal: Money  # what is usual by now, up to where there is data
    closing: Money
    normal_by_day: tuple[Money, ...]  # at the end of each day, with every account loaded


@dataclass(frozen=True)
class PaceTotal:
    spent: Money
    budget: Money
    normal: Money
    closing: Money


@dataclass(frozen=True)
class PaceMovement:
    """A movement that counts in the month, maybe paid in another one."""

    movement_id: int
    on: date
    category_id: int | None  # its own, not that of its line
    direction: Direction
    value: Money
    extraordinary: bool  # in the contingency line instead of that of its category
    receipt: bool


@dataclass(frozen=True)
class MonthPace:
    month: date
    lines: tuple[PaceLine, ...]
    contingency: PaceLine
    income: PaceTotal
    expense: PaceTotal  # with the contingency
    principal: PaceTotal  # of the loans, apart: it is not an expense
    movements: tuple[PaceMovement, ...]
    pending: tuple[Receipt, ...]
    missing: tuple[Receipt, ...]  # they have not come and are no longer expected
    provisional: bool
    assumed_loans: tuple[int, ...] = ()  # movements taken for the payment of a loan, not linked


# ---------------------------------------------------------------- the shared analysis


def _day_of(month: date, day: int) -> date:
    return month.replace(day=min(day, month_end(month).day))


def _months_back(month: date, n: int) -> list[date]:
    """The `n` months before `month`, oldest first."""
    return [add_months(month, -k) for k in range(n, 0, -1)]


def _sum_by[K](pairs: Iterable[tuple[K, Decimal]]) -> dict[K, Decimal]:
    out: dict[K, Decimal] = defaultdict(lambda: ZERO)
    for key, value in pairs:
        out[key] += value
    return out


class _Analysis:
    """What the history says, once, for the estimate and for the pace."""

    def __init__(self, data: EstimateInput) -> None:
        self.data = data
        self.month = month_start(data.today)
        self.history = self._history()
        self.rows = [
            r for r in data.rows if r.on <= data.today and r.movement_id not in data.loans_paid
        ]
        self.unloaded = self._unloaded()
        found = detect_series(
            [r for r in self.rows if not r.extraordinary],
            self.month,
            groups=data.groups,
            data_until=data.data_until,
            yearly_categories=data.yearly_categories,
            months=data.months_chosen,
        )
        self.answers = self._latest_answers()
        self.series = [
            s
            for s in found
            if (s.direction, s.key, s.currency) not in data.not_recurring
            and not (s.possible and self._declined(None, s.key[1], s.direction, s.anchors[0].month))
        ]
        self.recurring = {c.movement_id for s in self.series for c in s.charges}
        self.loan_keys: dict[int, set[str]] = defaultdict(set)  # loan -> texts of its charges
        self.replaced: set[int] = set()  # positions in `series` that something else counts
        self.by_id = {r.movement_id: r for r in self.rows}
        self._replace_by_loans()
        self.assumed = self._assume_loans()
        self.covered = self._cover_by_items()
        self.extra_pays, possible_pays = self._extra_pays()
        self.extraordinary: dict[int, CountedRow] = {}  # of the window
        self.usual: dict[Line, Decimal] = {}
        self.usual_rows: list[CountedRow] = []
        self.category_specials: list[PossibleSpecial] = []
        possible = self._usual()
        self.specials, self.possible = self._answered(
            [*self.category_specials, *self.extra_pays], [*possible, *possible_pays]
        )

    # -- helpers

    def _latest_answers(self) -> dict[AnswerKey, SpecialAnswer]:
        last = add_months(self.month, self.data.months - 1)
        return {
            (a.category_id, a.group_key, a.direction, a.month_of_year): a
            for a in sorted(self.data.specials, key=lambda a: a.valid_from)
            if a.valid_from <= last
        }

    def _declined(
        self, category_id: int | None, group_key: str | None, direction: Direction, k: int
    ) -> bool:
        """The user said that it does not come back: it is like any other spending."""
        answer = self.answers.get((category_id, group_key, direction, k))
        return answer is not None and not answer.accepted

    def _history(self) -> int:
        first = self.data.first_month
        if first is None:
            return 0
        n = (self.month.year - first.year) * 12 + self.month.month - first.month
        return max(0, n)

    def _unloaded(self) -> int:
        """How many of the last complete months lack their end in some account: they are not what
        is usual. It is lacking when there is nothing for longer than the longest time between two
        movements of the account in the twelve months before. An account with less than an expense
        a month does not count for this, and neither does what would leave too few months to
        estimate anything."""
        n = min(self.history, WINDOW_MONTHS)
        inside = set(_months_back(self.month, n))
        used = Counter(
            r.account_id
            for r in self.data.rows
            if r.side == "expense" and month_start(r.on) in inside
        )
        days: dict[int, set[date]] = defaultdict(set)
        for r in self.rows:
            if r.on >= add_months(self.month, -WINDOW_MONTHS):
                days[r.account_id].add(r.on)
        loaded = []  # up to when nothing seems to be lacking
        for account, until in self.data.data_until.items():
            if used[account] >= max(n, 1):
                on = sorted(days[account])
                gaps = (after - before for before, after in pairwise(on))
                loaded.append(until + max(gaps, default=timedelta(0)))
        missing = 0
        while (
            missing < min(UNLOADED_MONTHS, self.history - MIN_MONTHS)
            and loaded
            and min(loaded) < month_end(add_months(self.month, -missing - 1))
        ):
            missing += 1
        return missing

    def top(self, category_id: int | None) -> int | None:
        """The first level it is under today: old movements follow their category."""
        info = None if category_id is None else self.data.categories.get(category_id)
        return category_id if info is None or info.parent_id is None else info.parent_id

    def month_of_row(self, r: CountedRow) -> date:
        return self.data.months_chosen.get(r.movement_id) or month_start(r.on)

    def text_group(self, r: CountedRow) -> str | None:
        return None if r.text_key is None else self.data.groups.get(r.text_key, r.text_key)

    # -- nothing counts twice

    def _replace_by_loans(self) -> None:
        """A series that is the payment of a loan, not linked yet: the loan already counts it."""
        for n, s in enumerate(self.series):
            if s.direction != "expense":
                continue
            last = s.charges[-1]
            for due in self.data.loans:
                if (
                    day_gap(last.on.day, due.due.day) <= SHIFT_DAYS
                    and s.periodicity != "yearly"
                    and due.account_id in (None, last.account_id)
                    and abs(last.amount_base - due.total) <= LOAN_AMOUNT_TOL * due.total
                ):
                    self.loan_keys[due.ref[0]].add(s.key[1])
                    self.replaced.add(n)
                    break

    def _assume_loans(self) -> frozenset[int]:
        """The charges that pay a due and are not linked yet, by account, amount and date. They
        count as if they were linked: the interest is an expense and the principal goes apart.
        Without this, the payment of the month would be spent in full and still expected."""
        data = self.data
        linked = {x.ref for x in data.loans_paid.values()}
        dues = [x for x in data.loans if x.ref not in linked and x.total > 0]
        if not dues:
            return frozenset()
        since = min(x.due for x in dues) - timedelta(days=LATE_DAYS)
        rows = [
            r
            for r in self.rows
            if r.on >= since
            and r.side == "expense"
            and r.value > 0
            and r.part == "whole"
            and r.movement_id not in data.item_links
        ]
        pairs = sorted(
            (abs((r.on - x.due).days), abs(r.value - x.total), x.due, n, r.movement_id)
            for n, x in enumerate(dues)
            for r in rows
            if x.account_id in (None, r.account_id)
            and abs((r.on - x.due).days) <= LATE_DAYS
            and abs(r.value - x.total) <= LOAN_AMOUNT_TOL * x.total
        )
        found: dict[int, LoanCharge] = {}
        for _, _, _, n, movement in pairs:
            if movement not in found and dues[n] not in found.values():
                found[movement] = dues[n]
        if not found:
            return frozenset()
        paid = dict(data.loans_paid)
        out: list[CountedRow] = []
        for r in data.rows:
            due = found.get(r.movement_id)
            if due is None:
                out.append(r)
                continue
            # what differs from the calculation, a few cents, is interest
            cost = max(ZERO, r.value - due.principal)
            paid[r.movement_id] = LoanPaid(due.ref, due.due, r.on, r.value - cost)
            out.append(
                replace(
                    r,
                    amount=-cost,
                    amount_base=-cost,
                    value=cost,
                    category_id=data.interest_category,
                    part="interest",
                    extraordinary=False,
                )
            )
        self.data = replace(data, rows=out, loans_paid=paid)
        self.rows = [r for r in self.rows if r.movement_id not in found]
        return frozenset(found)

    def _cover_by_items(self) -> set[int]:
        """The movements that the active planned items already count, besides those of a series.

        An item is known by the movements linked to it and by its counterparty. One that has
        neither is known by its category, whose whole history it replaces, as in the forecast
        (5.8.2)."""
        data = self.data
        active = {p.id: p for p in data.items if p.active}
        by_id = self.by_id
        covered = {mid for mid, (item, _) in data.item_links.items() if item in active}
        self.item_keys: dict[int, set[str]] = {i: set() for i in active}
        linked_to: dict[int, set[int]] = defaultdict(set)
        for mid, (item, _) in data.item_links.items():
            if item in active and mid in by_id:
                linked_to[item].add(mid)
        start = add_months(self.month, -data.window)
        end = month_end(add_months(self.month, data.months - 1))
        for p in active.values():
            keys = self.item_keys[p.id]
            if p.counterparty_key is not None:
                keys.add(p.counterparty_key)
                keys.add(data.groups.get(p.counterparty_key, p.counterparty_key))
            if p.recurrence == "none" or (p.until is not None and p.until < start):
                continue
            dues = planned_occurrences(p, start, end)
            comes_back = any(d >= self.month for d in dues)
            by_category = not keys and not linked_to[p.id] and p.category_id is not None
            for n, s in enumerate(self.series):
                if s.direction != p.direction or n in self.replaced:
                    continue
                last = by_id[s.charges[-1].movement_id]
                if (
                    linked_to[p.id] & {c.movement_id for c in s.charges}
                    or keys & {last.cp_key, last.text_key, s.key[1]}
                    or (by_category and self._inside(s.category_id, p.category_id))
                    or self._looks_like(p, dues, s, last)
                ):
                    keys.add(s.key[1])
                    ended = p.until is not None and last.on <= p.until + timedelta(days=LATE_DAYS)
                    if comes_back or ended:
                        self.replaced.add(n)
            for r in self.rows:
                if r.side == p.direction and (
                    (keys and not keys.isdisjoint((r.cp_key, r.text_key, self.text_group(r))))
                    or (by_category and self._inside(r.category_id, p.category_id))
                ):
                    covered.add(r.movement_id)
        return covered

    def _inside(self, category_id: int | None, parent: int | None) -> bool:
        if category_id is None:
            return False
        info = self.data.categories.get(category_id)
        return category_id == parent or (info is not None and info.parent_id == parent)

    def _looks_like(
        self, p: PlannedItemInfo, dues: Sequence[date], s: RecurringSeries, last: CountedRow
    ) -> bool:
        """The forecast would propose to link a charge like the last one, on its next date, with
        the item (5.8.4)."""
        margin = timedelta(days=LINK_MAX_DAYS)
        in_base = replace(last, currency=p.currency, amount=last.amount_base)
        tracked = replace(p, tracked_from=date.min)
        return any(
            link_relation(tracked, d, replace(in_base, on=on), self.data.categories)
            for d in dues
            for on in s.dues(d - margin, d + margin)
        )

    # -- income

    def _month_totals(self, s: RecurringSeries) -> dict[date, Decimal]:
        """What a payer paid in each complete month."""
        return _sum_by((c.month, c.amount_base) for c in s.charges if c.on < self.month)

    def series_amount(self, s: RecurringSeries, month: date) -> Money:
        """What is expected of each charge of a series in `month`.

        An expense, its last real charge: in the current month, the last before it, so that the
        plan does not follow what is being paid. A payer, its last month; a rise counts once it
        has come two months in a row, and an extra pay is not one."""
        if s.direction == "income" and s.periodicity == "monthly" and not s.variable:
            totals = self._month_totals(s)
            return min(totals[m] for m in sorted(totals)[-2:]) / Decimal(s.per_period)
        earlier = [c for c in s.charges if c.on < self.month]
        return (earlier if month <= self.month else s.charges)[-1].amount_base

    def _extra_pays(self) -> tuple[list[PossibleSpecial], list[PossibleSpecial]]:
        """What the usual payers pay over their amount in a month: (seen two years, seen once)."""
        found: list[PossibleSpecial] = []
        possible: list[PossibleSpecial] = []
        for s in self.series:
            if s.direction != "income" or s.periodicity != "monthly" or s.variable:
                continue
            totals = self._month_totals(s)
            seen: dict[int, list[tuple[date, Decimal]]] = defaultdict(list)
            for month in _months_back(self.month, 2 * WINDOW_MONTHS):
                if month not in totals:
                    continue
                near = sorted(
                    totals[m] for k in range(-2, 3) if (m := add_months(month, k)) in totals
                )
                middle = len(near) // 2
                base = near[middle] if len(near) % 2 else (near[middle - 1] + near[middle]) / 2
                if is_extra_pay(totals[month], base):
                    seen[month.month].append((month, totals[month] - base))
            for k, years in seen.items():
                observed = [
                    m
                    for m in _months_back(self.month, 2 * WINDOW_MONTHS)
                    if m.month == k and m in totals
                ]
                month = years[-1][0]
                amount = sum((v for _, v in years), ZERO) / Decimal(len(years))
                if month != observed[-1] or self._planned_apart(s, k, amount):
                    continue
                charges = [c for c in s.charges if c.month == month]
                twice = len(years) == SPECIAL_YEARS
                extra = PossibleSpecial(
                    s.category_id,
                    s.key[1],
                    "income",
                    k,
                    amount,
                    "proposed" if twice else "possible",
                    # the day it came apart from the usual pay, if it did
                    max(charges, key=lambda c: day_gap(c.on.day, s.day)).on.day
                    if len(charges) > s.per_period
                    else None,
                )
                (found if twice else possible).append(extra)
        return found, possible

    def _planned_apart(self, s: RecurringSeries, month_of_year: int, amount: Money) -> bool:
        """The user already planned the extra pay: an item that is not monthly and comes then, of
        that payer or category or, if it says neither, of much the same amount."""
        for p in self.data.items:
            if (
                not p.active
                or p.direction != s.direction
                or RECURRENCE_MONTHS.get(p.recurrence) == 1
            ):
                continue
            keys = self.item_keys[p.id]
            if keys:
                same = s.key[1] in keys
            elif p.category_id is not None:
                same = self.top(p.category_id) == self.top(s.category_id)
            else:
                same = abs(p.amount - amount) <= RECUR_TOLERANCE * amount
            if not same:
                continue
            end = month_end(add_months(self.month, 11))
            if any(d.month == month_of_year for d in planned_occurrences(p, self.month, end)):
                return True
        return False

    # -- what is usual

    def _usual(self) -> list[PossibleSpecial]:
        """Fills `usual`, `usual_rows`, `extraordinary` and `category_specials`."""
        data = self.data
        until, loaded = add_months(self.month, -self.unloaded), self.history - self.unloaded
        n = min(loaded, 2 * WINDOW_MONTHS)
        months = _months_back(until, n)
        inside = set(months)
        suggested = {
            i for i in suggest_extraordinary(self.rows, data.categories) if i not in data.ordinary
        }
        self.suggested = suggested
        plain: list[CountedRow] = []
        apart: list[CountedRow] = []
        for r in self.rows:
            if (
                r.movement_id in self.recurring
                or r.movement_id in self.covered
                or self.month_of_row(r) not in inside
            ):
                continue
            if r.extraordinary:
                if r.side == "expense":
                    self.extraordinary[r.movement_id] = r
            elif r.movement_id in suggested:
                apart.append(r)
            else:
                plain.append(r)

        def totals(rows: Iterable[CountedRow]) -> dict[tuple[Line, date], Decimal]:
            return _sum_by(
                (((self.top(r.category_id), r.side), self.month_of_row(r)), r.value) for r in rows
            )

        usual, both = totals(plain), totals([*plain, *apart])
        excess: dict[Line, dict[date, Decimal]] = defaultdict(dict)
        repeated: set[tuple[Line, date]] = set()
        possible: list[PossibleSpecial] = []
        for line in dict.fromkeys(key for key, _ in both):
            for k in range(1, 13) if n >= WINDOW_MONTHS else ():
                years = [m for m in months if m.month == k]
                others = [m for m in months if m.month != k]
                base = sum((usual.get((line, m), ZERO) for m in others), ZERO) / len(others)
                # what comes back the year after is not extraordinary
                source = both if len(years) == SPECIAL_YEARS else usual
                over = {m: source.get((line, m), ZERO) for m in years}
                if (
                    self._declined(line[0], None, line[1], k)
                    or base < 0
                    or not all(
                        v > SPECIAL_OVER * base and v - base > EXTRA_MIN for v in over.values()
                    )
                ):
                    continue
                for m, value in over.items():
                    excess[line][m] = value - base
                amount = sum(excess[line][m] for m in years) / Decimal(len(years))
                twice = len(years) == SPECIAL_YEARS
                if twice:
                    repeated |= {(line, m) for m in years}
                (self.category_specials if twice else possible).append(
                    PossibleSpecial(
                        line[0], None, line[1], k, amount, "proposed" if twice else "possible"
                    )
                )
        kept = [
            r
            for r in apart
            if ((self.top(r.category_id), r.side), self.month_of_row(r)) in repeated
        ]
        kept_ids = {r.movement_id for r in kept}
        self.extraordinary |= {r.movement_id: r for r in apart if r.movement_id not in kept_ids}
        self.window = min(loaded, data.window)
        window = set(_months_back(until, self.window))
        self.extraordinary = {
            i: r for i, r in self.extraordinary.items() if self.month_of_row(r) in window
        }
        self.usual_rows = [r for r in [*plain, *kept] if self.month_of_row(r) in window]
        if self.window < MIN_MONTHS:
            return possible
        sums = _sum_by(((self.top(r.category_id), r.side), r.value) for r in self.usual_rows)
        for line, value in sums.items():
            left = value - sum((v for m, v in excess[line].items() if m in window), ZERO)
            self.usual[line] = max(ZERO, left / Decimal(self.window))
        return possible

    @property
    def contingency(self) -> Money:
        if self.window < MIN_MONTHS:
            return ZERO
        return sum((r.value for r in self.extraordinary.values()), ZERO) / Decimal(self.window)

    def _answered(
        self, proposed: Sequence[PossibleSpecial], possible: Sequence[PossibleSpecial]
    ) -> tuple[list[PossibleSpecial], list[PossibleSpecial]]:
        """(those that are added, the questions), with what the user answered.

        A charge of a yearly kind seen once is a question too. An answer about a payer or a charge
        whose dates are already known by themselves (two years) is not added again."""
        questions = [
            *possible,
            *(
                PossibleSpecial(
                    s.category_id,
                    s.key[1],
                    s.direction,
                    s.anchors[0].month,
                    s.charges[0].amount_base,
                    "possible",
                    s.anchors[0].day,
                )
                for n, s in enumerate(self.series)
                if s.possible and n not in self.replaced and s.alive(self.data.today)
            ),
        ]
        known = {
            (s.direction, s.key[1])
            for s in self.series
            if s.periodicity != "monthly" and not s.possible
        }

        added: list[PossibleSpecial] = []
        asked: list[PossibleSpecial] = []
        seen = {
            # an answer about a payer does not depend on the category of its payments
            (x.category_id if x.group_key is None else None, x.group_key, x.direction,
             x.month_of_year): x
            for x in [*proposed, *questions]
        }  # fmt: skip
        for k, x in seen.items():
            if k not in self.answers:
                (asked if x.state == "possible" else added).append(x)
        category_of = {s.key[1]: s.category_id for s in self.series}
        for k, a in self.answers.items():
            if not a.accepted or (a.direction, a.group_key) in known:
                continue
            before = seen.get(k)
            added.append(
                PossibleSpecial(
                    a.category_id if a.group_key is None else category_of.get(a.group_key),
                    a.group_key,
                    a.direction,
                    a.month_of_year,
                    a.amount,
                    "accepted",
                    None if before is None else before.day,
                )
            )
        return added, asked

    def _planned_once(self, s: RecurringSeries, due: date, last: CountedRow) -> bool:
        """The user already planned that charge by itself, as a one-off item."""
        charge = replace(last, on=due, amount=last.amount_base)
        for p in self.data.items:
            if not p.active or p.recurrence != "none" or p.direction != s.direction:
                continue
            if s.key[1] in self.item_keys[p.id]:
                if month_start(p.first_due) == month_start(due):
                    return True
            elif link_relation(
                replace(p, tracked_from=date.min),
                p.first_due,
                replace(charge, currency=p.currency),
                self.data.categories,
            ):
                return True
        return False

    # -- receipts

    def receipts(self, start: date, end: date) -> list[Receipt]:
        """Everything with a date in [start, end], by date."""
        data = self.data
        out: list[Receipt] = []
        for n, s in enumerate(self.series):
            if s.possible or n in self.replaced:
                continue
            last = self.by_id[s.charges[-1].movement_id]
            for due in s.dues(start, end):
                month = month_start(due)
                if self._planned_once(s, due, last):
                    continue
                # what was alive when the current month began is expected in it
                if s.alive(self.month if month <= self.month else data.today):
                    out.append(
                        Receipt(
                            "series",
                            f"{s.key[0]}:{s.key[1]}:{s.currency}",
                            s.direction,
                            s.category_id,
                            due,
                            self.series_amount(s, month),
                            account_id=s.account_id,
                            keys=frozenset({s.key[1]}),
                        )
                    )
        accounts = {
            item: r.account_id
            for r in self.rows
            if r.movement_id in data.item_links
            for item in (data.item_links[r.movement_id][0],)
        }
        for p in data.items:
            if p.id in data.repeated_items:
                continue
            out += [
                Receipt(
                    "planned",
                    str(p.id),
                    p.direction,
                    p.category_id,
                    due,
                    p.amount,
                    account_id=p.account_id or accounts.get(p.id),
                    keys=frozenset(self.item_keys.get(p.id, ())),
                )
                for due in planned_occurrences(p, start, end)
            ]
        for x in data.loans:
            if not start <= x.due <= end:
                continue
            ref = ":".join(map(str, x.ref))
            keys = frozenset(self.loan_keys.get(x.ref[0], ()))
            out.append(
                Receipt(
                    "loan", ref, "expense", data.interest_category, x.due, x.interest,
                    x.principal, x.account_id, keys,
                )
            )  # fmt: skip
            if x.fee:
                out.append(
                    Receipt(
                        "loan", ref, "expense", data.fees_category, x.due, x.fee,
                        account_id=x.account_id, keys=keys, part="fee",
                    )
                )  # fmt: skip
        out.sort(key=lambda r: (r.due, r.source, r.ref, r.part))
        return out

    # -- accepted amounts

    def accepted(self, month: date) -> tuple[dict[Line, Money], Money | None]:
        """What the user accepted that is in force in `month`: (usual amounts, contingency)."""
        usual: dict[Line, Money] = {}
        contingency: Money | None = None
        for a in sorted(self.data.accepted, key=lambda a: a.valid_from):
            if a.valid_from > month:
                break
            if a.kind == "contingency":
                contingency = a.amount
            elif self.top(a.category_id) == a.category_id:  # still a first level
                usual[(a.category_id, a.direction)] = a.amount
        return usual, contingency


def is_extra_pay(paid: Money, base: Money) -> bool:
    over = paid - base
    return over > EXTRA_PAY_OVER * base and over > EXTRA_MIN


# ---------------------------------------------------------------- the estimate


@in_calc_context
def estimate(data: EstimateInput) -> Estimate:
    """The months from that of `data.today` on, one by one (SPEC 16.3.2)."""
    return _estimate(_Analysis(data))


def _estimate(a: _Analysis) -> Estimate:
    data = a.data
    months = tuple(add_months(a.month, k) for k in range(data.months))
    receipts = a.receipts(a.month, month_end(months[-1]))
    by_line = _sum_by(
        (((a.top(r.category_id), r.direction), month_start(r.due)), r.amount) for r in receipts
    )
    special = _sum_by(
        (((a.top(s.category_id), s.direction), s.month_of_year), s.amount) for s in a.specials
    )
    lines: list[EstimateLine] = []
    contingencies: list[Money] = []
    accepted_now = [a.accepted(m) for m in months]
    keys = {
        *(line for line, _ in by_line),
        *(line for line, _ in special),
        *a.usual,
        *(line for usual, _ in accepted_now for line in usual),
    }
    ordered = sorted(keys, key=lambda x: (x[1] != "income", x[0] is None, x[0] or 0))
    for month, (usual, contingency) in zip(months, accepted_now, strict=True):
        contingencies.append(a.contingency if contingency is None else contingency)
        for line in ordered:
            proposed = a.usual.get(line, ZERO)
            lines.append(
                EstimateLine(
                    line[0],
                    line[1],
                    month,
                    by_line.get((line, month), ZERO),
                    usual.get(line, proposed),
                    special.get((line, month.month), ZERO),
                    proposed,
                    line in usual,
                )
            )
    return Estimate(
        months,
        tuple(lines),
        a.contingency,
        tuple(a.possible),
        tuple(receipts),
        a.window,
        a.window < CURVE_MONTHS,
        tuple(a.specials),
        tuple(contingencies),
        accepted_now[0][1] is not None,
        a.unloaded,
    )


@in_calc_context
def monthly_net(found: Estimate, left: Mapping[date, MonthPace]) -> list[Money]:
    """What comes in less what goes out in each month, with the principal of the loans; of the
    months in `left`, only what is still to come (SPEC 16.3.8)."""
    out: list[Money] = []
    for month in found.months:
        pace = left.get(month)
        if pace is None:
            net = found.total(month, "income") - found.total(month, "expense")
            out.append(net - found.principal(month))
        else:
            income, expense, principal = pace.income, pace.expense, pace.principal
            out.append(
                (income.closing - income.spent)
                - (expense.closing - expense.spent)
                - (principal.closing - principal.spent)
            )
    return out


@in_calc_context
def unplanned_month(found: Estimate) -> tuple[Money, Money]:
    """(income, expenses) of a month, on average over the first year, that neither a planned item
    nor a loan puts in the estimate."""
    year = found.months[:12]
    out: dict[Direction, Decimal] = {
        "income": ZERO,
        "expense": sum(found.contingency_by_month[: len(year)], ZERO),
    }
    for x in found.lines:
        if x.month in year:
            out[x.direction] += x.usual + x.special
    for r in found.receipts:
        if r.source == "series" and month_start(r.due) in year:
            out[r.direction] += r.amount
    return out["income"] / Decimal(len(year)), out["expense"] / Decimal(len(year))


@in_calc_context
def recurring_series(data: EstimateInput) -> tuple[RecurringSeries, ...]:
    """What repeats and is still alive, also what a planned item or a loan already counts."""
    a = _Analysis(data)
    return tuple(s for s in a.series if s.alive(data.today))


# ---------------------------------------------------------------- the pace of a month


class _Curve:
    """F(c, d): the part of the usual spending of a line that is usually done at the end of day
    `d` of a month of `days` days, the mean of its months. Between 0 and 1, and never less than
    the day before, though a refund takes the spending down."""

    def __init__(self, rows: Sequence[CountedRow], a: _Analysis) -> None:
        months: dict[date, list[tuple[int, Decimal]]] = defaultdict(list)
        for r in rows:
            month = a.month_of_row(r)
            last = month_end(month).day
            # chosen for another month by the user: at the nearest end of that one
            day = r.on.day if month_start(r.on) == month else (1 if r.on < month else last)
            months[month].append((day, r.value))
        self._months: list[tuple[int, list[int], list[Decimal]]] = []
        if a.window < CURVE_MONTHS:
            return
        for month, found in months.items():
            total = sum((v for _, v in found), ZERO)
            if total <= 0:
                continue
            found.sort(key=lambda x: x[0])
            done: list[Decimal] = []
            left = ZERO
            for _, value in found:
                left += value
                done.append(min(ONE, max(ZERO, left / total)))
            self._months.append((month_end(month).day, [d for d, _ in found], done))

    def by_day(self, days: int) -> list[Decimal]:
        """F for the days 0 to `days`."""
        out = [ZERO]
        for day in range(1, days + 1):
            if not self._months:
                out.append(Decimal(day) / Decimal(days))
                continue
            total = ZERO
            for length, at, done in self._months:
                n = bisect_right(at, day * length // days)
                total += done[n - 1] if n else ZERO
            out.append(max(out[-1], total / Decimal(len(self._months))))
        return out


@dataclass(frozen=True)
class _Paid:
    month_of: Mapping[int, date]  # movement -> month it counts in
    receipts: AbstractSet[int]  # positions of those that a movement paid
    movements: AbstractSet[int]  # those that paid one


def _match(
    a: _Analysis, rows: Sequence[CountedRow], receipts: Sequence[Receipt], today: date
) -> _Paid:
    """Which movement pays each receipt, one to one: by its link, by its text within `LATE_DAYS`
    of the date, nearest first, and last by its text in the same month. A receipt counts in the
    month of its date; the month the user chose always wins."""
    data = a.data
    month_of_row = {r.movement_id: a.month_of_row(r) for r in rows}
    by_id = {r.movement_id: r for r in rows}
    paid: set[int] = set()
    used: set[int] = set()
    by_ref: dict[tuple[str, str, date], list[int]] = defaultdict(list)
    for n, x in enumerate(receipts):
        by_ref[(x.source, x.ref, x.due)].append(n)

    def settle(n: int, movement: int, on: date) -> None:
        x = receipts[n]
        # the interest and the fee of a loan are paid with the same charge
        paid.update(by_ref[(x.source, x.ref, x.due)] if x.source == "loan" else [n])
        used.add(movement)
        if movement not in data.months_chosen and abs((on - x.due).days) <= LATE_DAYS:
            month_of_row[movement] = month_start(x.due)

    for movement, link in data.loans_paid.items():
        if link.on <= today:
            for n in by_ref.get(("loan", ":".join(map(str, link.ref)), link.due), ())[:1]:
                settle(n, movement, link.on)
    texts: dict[tuple[Direction, str], set[int]] = defaultdict(set)
    for r in rows:
        if r.movement_id in data.loans_paid or r.value <= 0:
            continue
        item = data.item_links.get(r.movement_id)
        found = () if item is None else by_ref.get(("planned", str(item[0]), item[1]), ())
        for n in found:
            settle(n, r.movement_id, r.on)
        for key in (r.cp_key, r.text_key, a.text_group(r)):
            if key is not None:
                texts[(r.side, key)].add(r.movement_id)
    for same_month in (False, True):
        pairs: list[tuple[int, Decimal, date, int, int]] = []
        for n, x in enumerate(receipts):
            for movement in {i for key in x.keys for i in texts.get((x.direction, key), ())}:
                r = by_id[movement]
                gap = abs((r.on - x.due).days)
                chosen = data.months_chosen.get(movement)
                near = gap <= LATE_DAYS if chosen is None else chosen == month_start(x.due)
                if near or (same_month and month_of_row[movement] == month_start(x.due)):
                    differs = abs(r.value - x.amount - x.principal)
                    pairs.append((gap, differs, x.due, n, movement))
        for _, _, _, n, movement in sorted(pairs):
            if movement not in used and n not in paid:
                settle(n, movement, by_id[movement].on)
    return _Paid(month_of_row, paid, used)


def _pays_apart(
    a: _Analysis, months: Iterable[date]
) -> list[tuple[Receipt, RecurringSeries | None]]:
    """The extra pays and yearly charges known by their payer, with their date."""
    payers = {(s.direction, s.key[1]): s for s in a.series if s.periodicity == "monthly"}
    out: list[tuple[Receipt, RecurringSeries | None]] = []
    for month in months:
        for x in a.specials:
            if x.group_key is None or x.month_of_year != month.month:
                continue
            payer = payers.get((x.direction, x.group_key))
            day = x.day or (31 if payer is None else payer.day)
            together = payer is not None and x.day is None
            receipt = Receipt(
                "series",
                f"special:{x.group_key}",
                x.direction,
                x.category_id,
                _day_of(month, day),
                x.amount,
                account_id=None if payer is None else payer.account_id,
                keys=frozenset() if together else frozenset({x.group_key}),
            )
            out.append((receipt, payer))
    return out


@in_calc_context
def month_pace(data: PaceInput) -> MonthPace:
    """What has been spent, what is usual by now and how the month will end (SPEC 16.3.4)."""
    a = _Analysis(data.plan)
    data = replace(data, plan=a.data)
    plan = _estimate(a)
    month = month_start(data.month)
    if month not in plan.months:
        raise ValueError("month outside the plan")
    end = month_end(month)
    days = end.day
    # nothing older pays what is due around the month, unless the user chose so
    since = add_months(month, -2)
    chosen = data.plan.months_chosen
    past = [r for r in data.plan.rows if r.on <= data.today]
    rows = [r for r in past if r.on >= since or r.movement_id in chosen]

    # what is paid, with the months around: a receipt may be paid in the month before or after
    receipts = a.receipts(add_months(month, -1), month_end(add_months(month, 1)))
    pays = _pays_apart(a, [add_months(month, k) for k in (-1, 0, 1)])
    regular = len(receipts)
    receipts += [x for x, _ in pays]
    paid = _match(a, rows, receipts, data.today)
    settled = set(paid.receipts)
    for n, (x, payer) in enumerate(pays, start=regular):
        if payer is None or n in settled:
            continue
        due_month = month_start(x.due)
        base = a.series_amount(payer, due_month) * payer.per_period
        received = sum(
            (
                r.value
                for r in rows
                if r.side == x.direction
                and a.text_group(r) == payer.key[1]
                and paid.month_of[r.movement_id] == due_month
            ),
            ZERO,
        )
        if is_extra_pay(received, base):  # it came with the usual pay, or another day
            settled.add(n)

    here = [r for r in rows if paid.month_of[r.movement_id] == month]
    special = _sum_by(
        ((a.top(x.category_id), x.direction), x.amount)
        for x in a.specials
        if x.group_key is None and x.month_of_year == month.month
    )

    def extraordinary(r: CountedRow) -> bool:
        if r.side != "expense" or r.movement_id in paid.movements:
            return False
        if r.extraordinary:
            return True
        return (
            r.movement_id in suggested
            and r.movement_id not in a.recurring
            and r.movement_id not in a.covered
            and (a.top(r.category_id), r.side) not in special
        )

    suggested = {
        i
        for i in suggest_extraordinary([r for r in past if r.on <= end], data.plan.categories)
        if i not in data.plan.ordinary
    }

    # how far there is data
    until = {account: min(d, data.today) for account, d in data.plan.data_until.items()}
    newest = max(until.values(), default=data.today)

    def seen(account: int | None) -> date:
        return newest if account is None else until.get(account, newest)

    def day_seen(account: int | None) -> int:
        """Day of the month up to which there is data: 0 before it, all of it after."""
        return min(max((seen(account) - month).days + 1, 0), days)

    pending: list[Receipt] = []
    missing: list[Receipt] = []
    due_here: list[Receipt] = []
    for n, x in enumerate(receipts):
        if month_start(x.due) != month:
            continue
        due_here.append(x)
        if n not in settled:
            late = seen(x.account_id) - x.due > timedelta(days=LATE_DAYS)
            (missing if late else pending).append(x)

    by_line: dict[Line, list[CountedRow]] = defaultdict(list)
    for r in a.usual_rows:
        by_line[(a.top(r.category_id), r.side)].append(r)
    apart = {r.movement_id for r in here if extraordinary(r)}
    lines_here: dict[Line, list[CountedRow]] = defaultdict(list)
    for r in here:
        if r.movement_id not in apart:
            lines_here[(a.top(r.category_id), r.side)].append(r)
    planned = {(x.category_id, x.direction): x for x in plan.lines if x.month == month}
    keys = [*planned, *(k for k in lines_here if k not in planned)]
    busiest = Counter(r.account_id for r in here)

    def one_account(found: Sequence[CountedRow]) -> int | None:
        """Without history, the account of the movements of the month."""
        counts = Counter(r.account_id for r in found) or busiest
        return min(counts, key=lambda x: (-counts[x], x)) if counts else None

    lines: list[PaceLine] = []
    for key in sorted(keys, key=lambda x: (x[1] != "income", x[0] is None, x[0] or 0)):
        mine = lines_here.get(key, [])
        line = planned.get(key)
        usual = ZERO if line is None else line.usual
        extra = special.get(key, ZERO)
        history = by_line.get(key, [])
        curve = _Curve(history, a).by_day(days)
        shares = {
            account: value
            for account, value in _sum_by((r.account_id, r.value) for r in history).items()
            if value > 0
        }
        whole = sum(shares.values(), ZERO)
        if whole == 0:
            account = one_account(mine)
            elapsed = curve[day_seen(account)]
        else:
            elapsed = sum((v * curve[day_seen(x)] for x, v in shares.items()), ZERO) / whole
        spent = sum((r.value for r in mine), ZERO)
        dated = [x for x in due_here if (a.top(x.category_id), x.direction) == key]
        free = sum((r.value for r in mine if r.movement_id not in paid.movements), ZERO)
        # of a special month, what the spending over the usual has not used up yet
        left = min(extra * (ONE - elapsed), max(ZERO, extra - max(ZERO, free - usual * elapsed)))
        to_come = sum((x.amount for x in pending if x in dated), ZERO)
        lines.append(
            PaceLine(
                key[0],
                key[1],
                spent,
                ZERO if line is None else line.total,
                sum((x.amount for x in dated if x.due <= seen(x.account_id)), ZERO)
                + (usual + extra) * elapsed,
                spent + to_come + usual * (ONE - elapsed) + left,
                tuple(
                    sum((x.amount for x in dated if x.due.day <= d), ZERO)
                    + (usual + extra) * curve[d]
                    for d in range(1, days + 1)
                ),
            )
        )

    reserve = plan.contingency_by_month[plan.months.index(month)]
    gone = Decimal(day_seen(None)) / Decimal(days)
    used = sum((r.value for r in here if r.movement_id in apart), ZERO)
    contingency = PaceLine(
        None,
        "expense",
        used,
        reserve,
        reserve * gone,
        used + reserve * (ONE - gone),
        tuple(reserve * Decimal(d) / Decimal(days) for d in range(1, days + 1)),
    )

    def total(direction: Direction) -> PaceTotal:
        found = [x for x in lines if x.direction == direction]
        if direction == "expense":
            found.append(contingency)
        return PaceTotal(
            sum((x.spent for x in found), ZERO),
            sum((x.budget for x in found), ZERO),
            sum((x.normal for x in found), ZERO),
            sum((x.closing for x in found), ZERO),
        )

    repaid = sum(
        (
            x.principal
            for x in data.plan.loans_paid.values()
            if x.on <= data.today
            and month_start(x.due if abs((x.on - x.due).days) <= LATE_DAYS else x.on) == month
        ),
        ZERO,
    )
    principal = PaceTotal(
        repaid,
        sum((x.principal for x in due_here), ZERO),
        sum((x.principal for x in due_here if x.due <= seen(x.account_id)), ZERO),
        repaid + sum((x.principal for x in pending), ZERO),
    )
    return MonthPace(
        month,
        tuple(lines),
        contingency,
        total("income"),
        total("expense"),
        principal,
        tuple(
            PaceMovement(
                r.movement_id,
                r.on,
                r.category_id,
                r.side,
                r.value,
                r.movement_id in apart,
                r.movement_id in paid.movements,
            )
            for r in here
        ),
        tuple(pending),
        tuple(missing),
        plan.provisional,
        tuple(r.movement_id for r in here if r.movement_id in a.assumed),
    )
