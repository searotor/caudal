"""The budget (SPEC 16.3.2 and 16.3.4): the estimate of the next months and the pace of one. Pure,
no database, no network, no clock.

    estimate(c, m) = receipts(c, m) + usual(c) + special(c, m)

per first-level category `c`, side and month `m`, and a contingency for the household. Every
amount is a `Decimal` in the base currency, computed with 34 digits and never quantized. The
budget and the forecast read the same estimate. What the user decides for a category is the whole
of a normal month, bills included, or of one month alone (16.3.14); of a loan, `Receipt.amount` is
only the interest and the fees, and `Receipt.principal` what the forecast also takes from the
account.

Import `app.core.calc.budget`.
"""

from __future__ import annotations

import heapq
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from collections.abc import Set as AbstractSet
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from decimal import Decimal
from functools import partial
from itertools import pairwise
from statistics import median
from typing import Final, Literal

from app.core.calc.alike import (
    MonthlyGuess,
    Pair,
    dearer_next_charges,
    follow_groups,
    joined_bills,
    monthly_guesses,
)
from app.core.calc.cashflow import (
    RECURRENCE_MONTHS,
    add_months,
    month_end,
    month_start,
    planned_occurrences,
)
from app.core.calc.extraordinary import EXTRA_MIN, suggest_extraordinary
from app.core.calc.forecast import (
    LINK_FIXED_TOL,
    LINK_MAX_DAYS,
    LINK_VARIABLE_TOL,
    RECUR_TOLERANCE,
)
from app.core.calc.model import CategoryInfo, CountedRow, Direction, PlannedItemInfo
from app.core.calc.numeric import ONE, ZERO, in_calc_context
from app.core.calc.planned_links import MATCH_PAIR_BUDGET, link_relation
from app.core.calc.recurring import (
    SHIFT_DAYS,
    VARIABLE_MONTHS,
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
LOAN_PART_MARGIN: Final = Decimal("0.05")
ITEM_CATEGORY_TOL: Final = Decimal("0.1")  # between a planned item and what it stands for
ITEM_PAID_TOL: Final = Decimal("0.25")  # what a payer charges for an item that is not monthly
ITEM_RISE_TOL: Final = Decimal("0.5")  # the same, when it charges more than the year before
MONTHLY_OVER: Final = 6  # dates a year of an item that counts as monthly
OFTEN: Final = 4  # charges of a payer in the last year: more than a yearly one has
ITEM_FAR_DAYS: Final = 45  # of what was paid another year for a yearly item
WARNING_OVER: Final = Decimal("0.05")  # the screens warn when the closing is over by more
UNLOADED_MONTHS: Final = 2  # as many as may be left out for not being loaded
# two years, what they may go back, and the year the oldest expenses are compared with
HISTORY_MONTHS: Final = 36 + UNLOADED_MONTHS

FAR: Final = timedelta(days=ITEM_FAR_DAYS)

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
    """What the user decided a month from `valid_from` on: for a category, all of a normal month
    (`total`), all of that month alone (`month`) or, up to 1.1.0, what is usual besides the bills
    (`usual`); or for the contingency."""

    kind: Literal["usual", "contingency", "total", "month"]
    category_id: int | None
    direction: Direction
    amount: Money
    valid_from: date


@dataclass(frozen=True)
class OneOff:
    """Something of one month that nobody can foresee, a trip: its amount and the movements the
    user put in it, which leave their category, whatever their date."""

    id: int
    month: date
    amount: Money
    movements: frozenset[int] = frozenset()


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
    loans: Sequence[LoanCharge] = ()  # those of the history and up to the month after the last
    loans_paid: Mapping[int, LoanPaid] = field(default_factory=dict)  # by movement
    loans_apart: Sequence[LoanCharge] = ()  # not linked, of the loans kept out of the forecast
    interest_category: int | None = None
    fees_category: int | None = None
    groups: Mapping[str, str] = field(default_factory=dict)  # text_key -> key of its group
    # text_key -> the words that name it, to find the same bill with another text (16.3.15)
    words: Mapping[str, Sequence[str]] = field(default_factory=dict)
    told_apart: AbstractSet[Pair] = frozenset()  # texts the user said are not the same
    not_recurring: AbstractSet[tuple[Direction, SeriesKey, str]] = frozenset()  # with currency
    # when it was said, by the same key: it was not of what has come every month since then
    yearly_categories: AbstractSet[int] = frozenset()  # where one charge may be a yearly one
    ordinary: AbstractSet[int] = frozenset()  # movements the user said are not extraordinary
    months_chosen: Mapping[int, date] = field(default_factory=dict)  # movement -> budget month
    data_until: Mapping[int, date] = field(default_factory=dict)  # by account
    accepted: Sequence[AcceptedAmount] = ()
    specials: Sequence[SpecialAnswer] = ()
    one_offs: Sequence[OneOff] = ()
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
    monthly: bool = False  # it comes in a normal month: the others are on top of it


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
    accepted: bool  # the amount is what the user decided
    monthly: Money = ZERO  # of the receipts, those of a normal month
    decided: Literal["usual", "total"] | None = None
    amount: Money | None = None  # what was decided for every month: that of `decided`
    alone: Money | None = None  # what was decided for this month alone

    @property
    def total(self) -> Money:
        """What is expected: never less than what has a date."""
        return self.receipts + self.usual + self.special

    @property
    def extra(self) -> Money:
        """What this month has on top of a normal one."""
        return self.receipts - self.monthly + self.special

    @property
    def budget(self) -> Money:
        """What the user wants to spend: it may be less than what has a date."""
        if self.alone is not None:
            return self.alone
        if self.amount is not None and self.decided == "total":
            return self.amount + self.extra
        return self.total

    @property
    def normal(self) -> Money:
        """The budget of a normal month."""
        if self.amount is not None and self.decided == "total":
            return self.amount
        if self.amount is not None:
            return self.monthly + self.amount
        return self.normal_proposed

    @property
    def normal_proposed(self) -> Money:
        return self.monthly + self.usual_proposed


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
    truncated: bool = False  # something may count twice: too much alike to look at all of it
    one_offs: tuple[OneOff, ...] = ()  # of those months
    monthly_guesses: tuple[MonthlyGuess, ...] = ()  # to ask: one bill with several texts?

    @in_calc_context
    def total(self, month: date, direction: Direction) -> Money:
        """All the categories, what has none and, of the expenses, the contingency and what is
        only of that month."""
        out = sum(
            (x.total for x in self.lines if x.month == month and x.direction == direction), ZERO
        )
        if direction == "expense":
            out += self.contingency_by_month[self.months.index(month)]
            out += sum((x.amount for x in self.one_offs if x.month == month), ZERO)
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
class OneOffPace:
    id: int
    amount: Money
    spent: Money
    closing: Money
    movements: tuple[int, ...]  # up to today


@dataclass(frozen=True)
class PaceMovement:
    """A movement that counts in the month, maybe paid in another one."""

    movement_id: int
    on: date
    category_id: int | None  # its own, not that of its line
    direction: Direction
    value: Money
    extraordinary: bool  # in the contingency line, or income apart from the budget
    receipt: bool


@dataclass(frozen=True)
class MonthPace:
    month: date
    lines: tuple[PaceLine, ...]
    contingency: PaceLine
    income: PaceTotal
    expense: PaceTotal  # with the contingency and what is only of this month
    principal: PaceTotal  # of the loans, apart: it is not an expense
    movements: tuple[PaceMovement, ...]
    pending: tuple[Receipt, ...]
    missing: tuple[Receipt, ...]  # they have not come and are no longer expected
    provisional: bool
    assumed_loans: tuple[int, ...] = ()  # movements taken for the payment of a loan, not linked
    truncated: bool = False  # as in the estimate
    one_offs: tuple[OneOffPace, ...] = ()
    extra_income: Money = Decimal(0)  # extraordinary: in the month, and in none of its totals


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


def _amounts_of(p: PlannedItemInfo) -> tuple[Decimal, Decimal]:
    """The amounts that can be of the item: outside them, `link_relation` always says no."""
    if not p.fixed and (p.amount_min is not None or p.amount_max is not None):
        return p.amount_min or ZERO, Decimal("Infinity") if p.amount_max is None else p.amount_max
    margin = (LINK_FIXED_TOL if p.fixed else LINK_VARIABLE_TOL) * p.amount
    return p.amount - margin, p.amount + margin


def _per_year(p: PlannedItemInfo) -> int:
    if p.recurrence == "none":
        return 0
    return len(p.months) if p.recurrence == "months" else 12 // RECURRENCE_MONTHS[p.recurrence]


def _is_monthly(p: PlannedItemInfo) -> bool:
    """It comes most of the months: only then it can stand for something that is monthly. An extra
    pay is never the salary, whoever pays it and whatever its amount."""
    return _per_year(p) > MONTHLY_OVER


def _far_days(p: PlannedItemInfo) -> int:
    per_year = _per_year(p)
    return 0 if per_year == 0 or _is_monthly(p) else 20 if per_year > 2 else ITEM_FAR_DAYS


def _dues_backwards(p: PlannedItemInfo, start: date, end: date) -> list[date]:
    """The dates of an item in [start, end], also those it would have had before it was planned."""
    if p.recurrence == "none":
        return planned_occurrences(p, start, end)
    last = end if p.until is None else min(end, p.until)
    if p.recurrence == "months":
        years = max(0, p.first_due.year - start.year + 1)
        first = add_months(p.first_due, -12 * years)
        return planned_occurrences(replace(p, first_due=first), start, end)
    step = RECURRENCE_MONTHS[p.recurrence]
    out = planned_occurrences(p, start, end)
    k = -1
    while (due := add_months(p.first_due, k * step)) >= start:
        if due <= last:
            out.append(due)
        k -= 1
    return sorted(out)


class _RowIndex:
    """The movements by side, date and amount, to look for the one that pays something. After
    `MATCH_PAIR_BUDGET` movements looked at, it finds nothing more and is `truncated`."""

    def __init__(self, rows: Iterable[CountedRow]) -> None:
        self.rows: dict[int, CountedRow] = {}
        self._at: dict[tuple[Direction, date], list[tuple[Decimal, int]]] = defaultdict(list)
        self._left = MATCH_PAIR_BUDGET
        self.truncated = False
        for r in rows:
            if r.value > 0:
                self.rows[r.movement_id] = r
                self._at[(r.side, r.on)].append((r.value, r.movement_id))
        for found in self._at.values():
            found.sort()

    def find(
        self, side: Direction, due: date, low: Decimal, high: Decimal, days: int
    ) -> Iterator[tuple[int, CountedRow]]:
        """(days away, movement) with an amount in [low, high], nearest to `due` first."""
        for gap in range(days + 1):
            for day in {due - timedelta(days=gap), due + timedelta(days=gap)}:
                same = self._at.get((side, day), ())
                for value, movement in same[bisect_left(same, (low, -1)) :]:
                    if value > high:
                        break
                    if self._left <= 0:
                        self.truncated = True
                        return
                    self._left -= 1
                    yield gap, self.rows[movement]

    def of_item(
        self, p: PlannedItemInfo, due: date, categories: Mapping[int, CategoryInfo]
    ) -> Iterator[tuple[int, CountedRow]]:
        """Those the forecast would propose to link with that date of the item (5.8.4)."""
        tracked = replace(p, tracked_from=date.min)
        low, high = _amounts_of(p)
        for gap, r in self.find(p.direction, due, low, high, LINK_MAX_DAYS):
            charge = replace(r, amount=r.amount_base, currency=p.currency)
            if link_relation(tracked, due, charge, categories):
                yield gap, r


class _SeriesIndex:
    """Which series each planned item may be, without going through all of them for each item."""

    def __init__(self, a: Analysis) -> None:
        self.a = a
        self.by_key: dict[tuple[Direction, str], list[int]] = defaultdict(list)
        self.by_movement: dict[int, int] = {}
        # by side, category and whether it is monthly: (amount, position)
        self.by_category: dict[tuple[Direction, int, bool], list[tuple[Decimal, int]]] = (
            defaultdict(list)
        )
        self.last: list[CountedRow] = []
        amounts: dict[tuple[Direction, bool], list[tuple[Decimal, int]]] = defaultdict(list)
        for n, s in enumerate(a.series):
            last = a.by_id[s.charges[-1].movement_id]
            # with two charges a month, both
            value = sum((c.amount_base for c in s.charges[-s.per_period :]), ZERO)
            value = value if last.amount_base > 0 else -value
            self.last.append(replace(last, amount=value))
            if n in a.replaced:
                continue
            for key in {last.cp_key, last.text_key, s.key[1]} - {None}:
                self.by_key[(s.direction, key or "")].append(n)
            for c in s.charges:
                self.by_movement[c.movement_id] = n
            for category in a._chain(s.category_id):
                self.by_category[(s.direction, category, s.periodicity == "monthly")].append(
                    (abs(value), n)
                )
            amounts[(s.direction, s.periodicity == "monthly")].append((abs(value), n))
        for same in self.by_category.values():
            same.sort()
        self.amounts = {k: sorted(v) for k, v in amounts.items()}
        self._dues: dict[int, list[date]] = {}
        self._left = MATCH_PAIR_BUDGET
        self.truncated = False
        margin = timedelta(days=ITEM_FAR_DAYS)
        self.start = add_months(a.month, -a.data.window) - margin
        self.end = month_end(add_months(a.month, a.data.months - 1)) + margin

    def of_item(
        self,
        p: PlannedItemInfo,
        dues: Sequence[date],
        keys: AbstractSet[str],
        linked: AbstractSet[int],
        by_category: bool,
    ) -> list[int]:
        found = {n for key in keys for n in self.by_key.get((p.direction, key), ())}
        for movement in linked:
            n = self.by_movement.get(movement)
            if n is not None and self.a.series[n].direction == p.direction:
                found.add(n)
        if by_category:
            found |= self._nearest(p, dues)
        tracked = replace(p, tracked_from=date.min)
        low, high = _amounts_of(p)
        monthly = _is_monthly(p)
        found = {n for n in found if (self.a.series[n].periodicity == "monthly") == monthly}
        same = self.amounts.get((p.direction, monthly), [])
        for value, n in same[bisect_left(same, (low, -1)) :]:
            if value > high:
                break
            if n in found or n in self.a.replaced:
                continue
            if self._left <= 0:
                self.truncated = True
                break
            self._left -= 1
            if self._may_be(p, n) and self._looks_like(tracked, dues, n):
                found.add(n)
        return list(found)

    def _may_be(self, p: PlannedItemInfo, n: int) -> bool:
        """When the user said what the item replaces, only what began with it is of the item too:
        the other salary of the household, of much the same amount, was already there."""
        first = self.a.series[n].charges[0].on
        return not p.any_payer or first >= p.first_due - timedelta(days=LINK_MAX_DAYS)

    def _nearest(self, p: PlannedItemInfo, dues: Sequence[date]) -> set[int]:
        """The series of its category that an item without a payer stands for: monthly if it is,
        else around the same dates, and with the nearest amount. The others are not of it."""
        same = self.by_category.get((p.direction, p.category_id or 0, _is_monthly(p)), [])
        margin, days = ITEM_CATEGORY_TOL * p.amount, _far_days(p)
        high = bisect_left(same, (p.amount, -1))
        low = high - 1
        while True:
            under = p.amount - same[low][0] if low >= 0 else None
            over = same[high][0] - p.amount if high < len(same) else None
            if under is not None and (over is None or under < over):
                gap, n, low = under, same[low][1], low - 1
            elif over is not None:
                gap, n, high = over, same[high][1], high + 1
            else:
                return set()
            if gap > margin:
                return set()
            if self._left <= 0:
                self.truncated = True
                return set()
            self._left -= 1
            if not self._may_be(p, n):
                continue
            if n not in self.a.replaced and (not days or self._near(dues, n, days)):
                return {n}

    def _looks_like(self, p: PlannedItemInfo, dues: Sequence[date], n: int) -> bool:
        """The forecast would propose to link a charge like the last one, on its next date, with
        the item (5.8.4)."""
        last = self.last[n]
        if last.currency != p.currency:
            last = replace(last, currency=p.currency)
        # everything but the date, that of the charge itself
        if not dues or not link_relation(p, last.on, last, self.a.data.categories):
            return False
        return self._near(dues, n, LINK_MAX_DAYS)

    def _near(self, dues: Sequence[date], n: int, days: int) -> bool:
        """The series has a date within `days` of one of `dues`."""
        mine = self._dues.get(n)
        if mine is None:
            mine = self._dues[n] = sorted(self.a.series[n].dues(self.start, self.end))
        margin = timedelta(days=days)
        for due in dues:
            at = bisect_left(mine, due - margin)
            if at < len(mine) and mine[at] <= due + margin:
                return True
        return False


class _Once:
    """The one-off planned items, by date."""

    def __init__(self, a: Analysis) -> None:
        self.texts: set[tuple[Direction, str, date]] = set()
        self.items: dict[Direction, list[tuple[PlannedItemInfo, Decimal, Decimal]]] = {
            "income": [], "expense": [],
        }  # fmt: skip
        once = {p.id for p in a.data.items if p.active and p.recurrence == "none"}
        for p in sorted(a.data.items, key=lambda p: p.first_due):
            if p.id in once:
                month = month_start(p.first_due)
                self.texts |= {(p.direction, key, month) for key in a.item_keys[p.id]}
                self.items[p.direction].append((replace(p, tracked_from=date.min), *_amounts_of(p)))
        self.dates = {k: [p.first_due for p, _, _ in v] for k, v in self.items.items()}
        # the charges of a series that the user linked to a one-off item, by month
        linked = {
            movement: month_start(due)
            for movement, (item, due) in a.data.item_links.items()
            if item in once
        }
        self.linked: set[tuple[Direction, SeriesKey, str, date]] = set()
        for s in a.series if linked else ():
            self.linked |= {
                (s.direction, s.key, s.currency, linked[c.movement_id])
                for c in s.charges
                if c.movement_id in linked
            }


_Payment = tuple[LoanCharge, Money, int | None]


def _without_principal(
    rows: Iterable[CountedRow], found: Mapping[int, _Payment]
) -> list[CountedRow]:
    """The rows, those of `found` with what they pay besides the principal."""
    out: list[CountedRow] = []
    for r in rows:
        if r.movement_id in found:
            _, principal, category = found[r.movement_id]
            # what differs from the calculation, a few cents, is interest
            cost = max(ZERO, r.value - principal)
            r = replace(
                r,
                amount=-cost,
                amount_base=-cost,
                value=cost,
                category_id=category,
                part="interest",
                extraordinary=False,
            )
        out.append(r)
    return out


class Analysis:
    """What the history says, once, for the estimate and for the pace."""

    def __init__(self, data: EstimateInput) -> None:
        apart = {i for x in data.one_offs for i in x.movements}
        # what is only of one month says nothing of the others, nor of its category
        self.apart = {r.movement_id: r for r in data.rows if r.movement_id in apart}
        if apart:
            data = replace(data, rows=[r for r in data.rows if r.movement_id not in apart])
        self.data = data
        self.month = month_start(data.today)
        self.history = self._history()
        self.rows = [
            r for r in data.rows if r.on <= data.today and r.movement_id not in data.loans_paid
        ]
        self.truncated = False  # there was too much alike to look for what pays each thing
        self._split_apart()
        self.unloaded = self._unloaded()
        regular = [r for r in self.rows if not r.extraordinary]
        by_id = {r.movement_id: r for r in regular}
        found = self._detect(regular)
        # the next charge of a bill whose texts the user joined, with yet another text
        self.followed = follow_groups(
            [r for r in data.rows if not r.extraordinary],
            found,
            data.groups,
            data.words,
            data.told_apart,
        )
        if self.followed:
            data = replace(data, groups={**data.groups, **self.followed})
            self.data = replace(self.data, groups=data.groups)
            found = self._detect(regular)
        guesses, repeated = monthly_guesses(
            regular, self.month, found, data.groups, data.words, data.told_apart
        )
        bills = [*guesses, *joined_bills(found, data.groups, data.words)]
        repeated |= dearer_next_charges(
            [by_id[s.charges[0].movement_id] for s in found if s.possible],
            bills,
            {g.movements[-1]: by_id[g.movements[-1]].on for g in bills},
            data.words,
        )
        self.answers = self._latest_answers()
        self.series = [
            s
            for s in found
            if (s.direction, s.key, s.currency) not in data.not_recurring
            and not (s.possible and self._declined(None, s.key[1], s.direction, s.anchors[0].month))
            and not (s.possible and s.charges[0].movement_id in repeated)
        ]
        self.recurring = {c.movement_id for s in self.series for c in s.charges}
        self.loan_keys: dict[int, set[str]] = defaultdict(set)  # loan -> texts of its charges
        # position in `series` -> since when something else counts it
        self.replaced: dict[int, date] = {}
        self.by_id = {r.movement_id: r for r in self.rows}
        self._replace_by_loans()
        self.assumed = self._assume_loans()
        self.covered = self._cover_by_items()
        # what an item or a loan already counts is no question
        counted = self.covered | self.assumed
        self.monthly_guesses = [g for g in guesses if counted.isdisjoint(g.movements)]
        self.once = _Once(self)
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

    def _detect(self, rows: Sequence[CountedRow]) -> list[RecurringSeries]:
        data = self.data
        return detect_series(
            rows,
            self.month,
            groups=data.groups,
            data_until=data.data_until,
            yearly_categories=data.yearly_categories,
            months=data.months_chosen,
        )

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
        since = add_months(self.month, -1)
        coming = [x for x in self.data.loans if x.due >= since]
        for n, s in enumerate(self.series):
            if s.direction != "expense":
                continue
            last = s.charges[-1]
            for due in coming:
                if (
                    day_gap(last.on.day, due.due.day) <= SHIFT_DAYS
                    and s.periodicity != "yearly"
                    and due.account_id in (None, last.account_id)
                    and abs(last.amount_base - due.total) <= LOAN_AMOUNT_TOL * due.total
                ):
                    self.loan_keys[due.ref[0]].add(s.key[1])
                    self.replaced[n] = date.min
                    break

    def _assume_loans(self) -> frozenset[int]:
        """The charges that pay a due and are not linked yet, by account, amount and date. They
        count as if they were linked: the interest is an expense and the principal goes apart.
        Without this, the payment of the month would be spent in full and still expected, and
        those of the months before would be usual spending."""
        data = self.data
        linked = {x.ref for x in data.loans_paid.values()}
        reach = data.today + timedelta(days=LATE_DAYS)
        dues = [x for x in data.loans if x.ref not in linked and x.total > 0 and x.due <= reach]
        found = self._payments(dues)
        if not found:
            return frozenset()
        paid = dict(data.loans_paid)
        for r in self.rows:
            if r.movement_id in found:
                due, principal, _ = found[r.movement_id]
                paid[r.movement_id] = LoanPaid(due.ref, due.due, r.on, min(r.value, principal))
        self.data = replace(data, rows=_without_principal(data.rows, found), loans_paid=paid)
        self.rows = [r for r in self.rows if r.movement_id not in found]
        for n, s in enumerate(self.series):
            last = found.get(s.charges[-1].movement_id)
            if last is not None and n not in self.replaced:
                self.loan_keys[last[0].ref[0]].add(s.key[1])
                self.replaced[n] = date.min
        return frozenset(found)

    def _split_apart(self) -> None:
        """The same for a loan that the user keeps out of the forecast, whose dues are nowhere: the
        interest of what is not linked yet repeats like that of what is."""
        reach = self.data.today + timedelta(days=LATE_DAYS)
        found = self._payments([x for x in self.data.loans_apart if x.total > 0 and x.due <= reach])
        if found:
            self.data = replace(self.data, rows=_without_principal(self.data.rows, found))
            self.rows = _without_principal(self.rows, found)

    def _payments(self, dues: Sequence[LoanCharge]) -> dict[int, _Payment]:
        """Movement -> the due it pays, how much of it is principal and the category of the rest."""
        data = self.data
        if not dues:
            return {}
        index = _RowIndex(
            r
            for r in self.rows
            if r.side == "expense"
            and r.part == "whole"
            # one linked to the item that repeats the loan pays the loan
            and data.item_links.get(r.movement_id, (None,))[0] in (None, *data.repeated_items)
        )

        def near(x: LoanCharge, amount: Money, margin: Money) -> Iterator[tuple[int, CountedRow]]:
            for gap, r in index.find("expense", x.due, amount - margin, amount + margin, LATE_DAYS):
                if x.account_id in (None, r.account_id):
                    yield gap, r

        pairs = sorted(
            (gap, abs(r.value - x.total), x.due, n, r.movement_id)
            for n, x in enumerate(dues)
            for gap, r in near(x, x.total, LOAN_AMOUNT_TOL * x.total)
        )
        self.truncated |= index.truncated
        found: dict[int, _Payment] = {}
        used: set[int] = set()
        early = [(n, x) for n, x in enumerate(dues) if x.ref[1] == "prepayment"]
        for n, x in early:
            parts, whole = self._in_parts(x, partial(near, x), found)
            if whole:
                found |= parts
                used.add(n)
        for _, _, _, n, movement in pairs:
            if movement not in found and n not in used:
                found[movement] = (dues[n], dues[n].principal, data.interest_category)
                used.add(n)
        for n, x in early:
            if n not in used:
                found |= self._in_parts(x, partial(near, x), found)[0]
        return found

    def _in_parts(
        self,
        x: LoanCharge,
        near: Callable[[Money, Money], Iterator[tuple[int, CountedRow]]],
        taken: Mapping[int, object],
    ) -> tuple[dict[int, _Payment], bool]:
        """An early repayment that the bank charged in several movements, and whether they are all
        there: the principal, the interest and the fee, or two of them together. Nothing without
        that of the principal, whose amount is known; only the rest may differ a little."""
        interest, fees = self.data.interest_category, self.data.fees_category
        p, i, f = x.principal, x.interest, x.fee
        ways: tuple[tuple[tuple[Money, Money, int | None], ...], ...] = (
            ((p, p, interest), (i, ZERO, interest), (f, ZERO, fees)),
            ((p + i, p, interest), (f, ZERO, fees)),
            ((p + f, p, fees), (i, ZERO, interest)),
            ((p, p, interest), (i + f, ZERO, interest)),
        )
        best: dict[int, _Payment] = {}
        most = 0
        for way in ways:
            found: dict[int, _Payment] = {}
            missing = False
            for amount, principal, category in way:
                if amount <= 0:
                    continue
                movement = next(
                    (
                        r.movement_id
                        for _, r in near(
                            amount, LOAN_PART_MARGIN + LOAN_AMOUNT_TOL * (amount - principal)
                        )
                        if r.movement_id not in taken and r.movement_id not in found
                    ),
                    None,
                )
                if movement is not None:
                    found[movement] = (x, principal, category)
                elif principal:
                    break
                else:
                    missing = True
            else:
                if not missing:
                    return found, True
                if len(found) > most:
                    best, most = found, len(found)
        return best, False

    def _cover_by_items(self) -> set[int]:
        """The movements that the active planned items already count, besides those of a series.

        An item is known by the movements linked to it and by its counterparty. One that has
        neither stands for the series of its category with the same periodicity and the nearest
        amount, and for the charges of the past that it would have been linked to. A monthly one
        that finds nothing takes its amount out of the usual spending of its category, where it
        already was (`from_usual`)."""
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
        index = _SeriesIndex(self)
        by_key: set[tuple[Direction, str]] = set()  # what covers a movement
        # what each item takes from it: the charges it already explains and the item it follows
        self.from_usual: list[tuple[PlannedItemInfo, Money, int | None]] = []
        # the payers whose item has not begun, or ends: before and after, usual spending
        self.later: list[tuple[date, date, Direction, frozenset[str]]] = []
        self.cuts: dict[Line, list[tuple[date, date, Money]]] = defaultdict(list)
        explained: dict[tuple[Direction, int | None], list[PlannedItemInfo]] = defaultdict(list)
        self.often = {
            key
            for key, n in Counter(
                r.text_key for r in self.rows if r.on >= add_months(self.month, -WINDOW_MONTHS)
            ).items()
            if key and n >= OFTEN
        }
        history = _RowIndex(
            r
            for r in self.rows
            if r.movement_id not in self.recurring
            and r.movement_id not in data.item_links
            and not r.extraordinary
        )
        past: set[int] = set()  # what a date of an item paid before it was linked

        def paid_before(p: PlannedItemInfo) -> int:
            linked = {due for _, (item, due) in data.item_links.items() if item == p.id}
            n = 0
            for due in _dues_backwards(p, start, data.today):
                if due in linked or (p.any_payer and due < p.first_due):
                    continue
                found = [r for _, r in history.of_item(p, due, data.categories)]
                found += self._like_item(p, due, history)
                for r in found:
                    if r.movement_id not in past:
                        past.add(r.movement_id)
                        n += 1
                        break
            return n

        for p in sorted(active.values(), key=lambda p: (p.first_due, p.id)):
            keys = self.item_keys[p.id]
            if p.counterparty_key is not None:
                keys.add(p.counterparty_key)
                keys.add(data.groups.get(p.counterparty_key, p.counterparty_key))
            if p.recurrence == "none":
                paid_before(p)
                continue
            if p.until is not None and p.until < start:
                continue
            dues = planned_occurrences(p, start, end)
            comes_back = any(d >= self.month for d in dues)
            monthly = _is_monthly(p)
            # what it stands for goes on until its first date
            since = month_start(p.first_due) if monthly else p.first_due - FAR
            by_category = (
                (not keys or p.any_payer) and not linked_to[p.id] and p.category_id is not None
            )
            own_key = bool(keys)
            waiting = index.of_item(p, dues, keys, linked_to[p.id], by_category)
            seen = set(waiting)
            stands = False
            heapq.heapify(waiting)
            while waiting:
                n = heapq.heappop(waiting)
                if n in self.replaced:
                    continue
                s = self.series[n]
                if s.key[1] not in keys:
                    keys.add(s.key[1])
                    # what follows with the same text is of the item too
                    for other in index.by_key[(p.direction, s.key[1])]:
                        same = (self.series[other].periodicity == "monthly") == monthly
                        if same and other > n and other not in seen:
                            seen.add(other)
                            heapq.heappush(waiting, other)
                last = by_id[s.charges[-1].movement_id]
                ended = p.until is not None and last.on <= p.until + timedelta(days=LATE_DAYS)
                if comes_back or ended:
                    self.replaced[n] = since if comes_back else date.min
                    stands = True
            waits = monthly and since > self.month
            # what a new payer has paid so far may not be a series yet
            before = 0 if waits or (stands and not p.any_payer) else paid_before(p)
            before_it = explained[(p.direction, p.category_id)]
            follows = next((q for q in before_it if (q.until or date.max) <= p.first_due), None)
            if by_category and not keys and monthly and comes_back:
                # the rent of now ends and another one begins: its amount is not in the usual
                if follows is not None:
                    before_it.remove(follows)
                self.from_usual.append(
                    (p, before * p.amount, None if follows is None else follows.id)
                )
                stands = True
            if monthly and (stands or before):
                before_it.append(p)
            ends = p.until is not None and self.month <= p.until < end
            if (waits or ends) and own_key:
                over = month_start(dues[-1]) if ends and dues else date.max
                self.later.append((since, over, p.direction, frozenset(keys)))
            elif monthly:
                by_key |= {(p.direction, key) for key in keys}
        for r in self.rows:
            if any((r.side, key) in by_key for key in (r.cp_key, r.text_key, self.text_group(r))):
                covered.add(r.movement_id)
        self.truncated |= index.truncated or history.truncated
        return covered | past

    def _like_item(self, p: PlannedItemInfo, due: date, rows: _RowIndex) -> Iterator[CountedRow]:
        """For an item that is not monthly, a charge of its payer or, without one, of its category
        and much the same amount, some weeks away: it is seldom paid on the same day each year.
        For a monthly one without a payer, the same a week away: a new salary of 2250 where 2300
        were planned. Without a payer, not one of those who charge often: that is any purchase."""
        days, keys = _far_days(p), self.item_keys[p.id]
        if _is_monthly(p) and (p.any_payer or not keys):
            days = LINK_MAX_DAYS
        if not days or (p.category_id is None and not keys):
            return
        known = bool(keys) and not p.any_payer
        margin = (ITEM_PAID_TOL if known else ITEM_CATEGORY_TOL) * p.amount
        for _, r in rows.find(p.direction, due, p.amount - margin, p.amount + margin, days):
            if (
                keys & {r.cp_key, r.text_key, self.text_group(r)}
                if known
                else r.text_key not in self.often and p.category_id in self._chain(r.category_id)
            ):
                yield r

    def _chain(self, category_id: int | None) -> tuple[int, ...]:
        """A category and the one it is under."""
        if category_id is None:
            return ()
        info = self.data.categories.get(category_id)
        if info is None or info.parent_id is None:
            return (category_id,)
        return (category_id, info.parent_id)

    # -- income

    def _month_totals(self, s: RecurringSeries) -> dict[date, Decimal]:
        """What a payer paid in each complete month."""
        return _sum_by((c.month, c.amount_base) for c in s.charges if c.on < self.month)

    def series_amount(self, s: RecurringSeries, month: date) -> Money:
        """What is expected of each charge of a series in `month`.

        An expense, its last real charge: in the current month, the last before it, so that the
        plan does not follow what is being paid. A payer, its last month; a rise counts once it
        has come two months in a row, and an extra pay is not one. With two charges a month, 70
        and 30 of the same company, half of the last month that had both."""
        if s.direction == "income" and s.periodicity == "monthly" and not s.variable:
            totals = self._month_totals(s)
            n = Counter(c.month for c in s.charges if c.on < self.month)
            # one of the two salaries of a month may still be to come
            whole = [m for m in sorted(totals)[:-1] if n[m] >= s.per_period]
            if totals and (n[max(totals)] >= s.per_period or not whole):
                whole.append(max(totals))
            if whole and whole[-1] < add_months(self.month, -2):
                whole = sorted(totals)  # one of them has not come for two months
            return min(totals[m] for m in whole[-2:]) / Decimal(s.per_period)
        earlier = [c for c in s.charges if c.on < self.month]
        if s.direction == "income" and s.variable:
            # its last one may carry an extra pay: the middle one of the last months does not
            totals = self._month_totals(s)
            return median(totals[m] for m in sorted(totals)[-VARIABLE_MONTHS:])
        if s.per_period > 1:
            both = Counter(c.month for c in earlier)
            last = max((m for m, n in both.items() if n == s.per_period), default=None)
            if last is not None and last < add_months(self.month, -2):
                last = max(both)  # one of them has not come for two months
            if last is not None:
                return self._month_totals(s)[last] / Decimal(s.per_period)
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
        self._take_items_out()
        return possible

    def _take_items_out(self) -> None:
        """A monthly item that no charge explains was already in the usual spending of its
        category, up to what there is of it: 300 planned for food and 300 usual are 300. From its
        first month to its last one; before and after, nothing changes. One that follows another
        takes the same as that one did. An item with a payer takes what is spent there."""
        gone: set[int] = set()
        of_key: dict[tuple[Direction, str], list[CountedRow]] = defaultdict(list)
        for r in self.usual_rows if self.later else ():
            for key in {r.cp_key, r.text_key, self.text_group(r)} - {None}:
                of_key[(r.side, key or "")].append(r)
        for since, last, side, keys in self.later:
            # each charge is of the first item that takes it
            found = {r.movement_id: r for key in keys for r in of_key.pop((side, key), ())}
            theirs = [r for i, r in found.items() if i not in gone]
            gone |= found.keys()
            of_payer = _sum_by(((self.top(r.category_id), r.side), r.value) for r in theirs)
            for line, value in of_payer.items():
                self.cuts[line].append((since, last, value / Decimal(self.window)))
        of_category = _sum_by(
            ((category, r.side), r.value)
            for r in self.usual_rows
            if r.movement_id not in gone
            for category in self._chain(r.category_id)
        )
        taken: dict[int, Decimal] = {}
        for p, before, follows in self.from_usual:
            line = (self.top(p.category_id), p.direction)
            there = [(x, p.direction) for x in self._chain(p.category_id)]
            left = min((of_category.get(x, ZERO) for x in there), default=ZERO)
            if follows is None:
                total = min(p.amount * self.window - before, left)
                for x in there:
                    of_category[x] -= max(ZERO, total)
            else:
                total = taken.get(follows, ZERO)
            if total <= 0 or line not in self.usual:
                continue
            taken[p.id] = total
            last = date.max
            if p.until is not None:
                last = month_start(planned_occurrences(p, p.first_due, p.until)[-1])
            self.cuts[line].append((month_start(p.first_due), last, total / Decimal(self.window)))

    def usual_in(self, line: Line, month: date) -> Money:
        cut = sum((x for a, b, x in self.cuts.get(line, ()) if a <= month <= b), ZERO)
        return max(ZERO, self.usual.get(line, ZERO) - cut)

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
        category_of = {(s.direction, s.key[1]): s.category_id for s in self.series}
        for k, a in self.answers.items():
            if not a.accepted or (a.direction, a.group_key) in known:
                continue
            before = seen.get(k)
            category = (
                a.category_id
                if a.group_key is None
                else category_of.get((a.direction, a.group_key))
            )
            left = a.amount - self._counted_since(a, category)
            if left <= 0:
                continue
            added.append(
                PossibleSpecial(
                    category,
                    a.group_key,
                    a.direction,
                    a.month_of_year,
                    left,
                    "accepted",
                    None if before is None else before.day,
                )
            )
        return added, asked

    def _counted_since(self, a: SpecialAnswer, category: int | None) -> Money:
        """What an accepted month has by itself since the user answered: a yearly charge that has
        come again, or an item for it. It is not added on top. What was already apart when the
        user answered was not in the question, unless it is of much the same amount."""
        top, k = self.top(category), a.month_of_year

        def of_it(amount: Money, since: date) -> bool:
            return since >= a.valid_from or abs(amount - a.amount) <= RECUR_TOLERANCE * a.amount

        out = ZERO
        for n, s in enumerate(self.series):
            if s.periodicity == "monthly" or s.possible or n in self.replaced:
                continue
            amount = s.charges[-1].amount_base
            if (
                s.direction == a.direction
                and self.top(s.category_id) == top
                and any(
                    x.month == k or (s.periodicity == "quarterly" and (x.month - k) % 3 == 0)
                    for x in s.anchors
                )
                and of_it(amount, s.charges[1].on)
            ):
                out += amount
        end = month_end(add_months(self.month, 11))
        for p in self.data.items:
            if not p.active or p.direction != a.direction or p.id in self.data.repeated_items:
                continue
            keys = self.item_keys[p.id]
            if a.group_key is not None and keys:
                same = a.group_key in keys
            else:
                same = p.category_id is None or self.top(p.category_id) == top
            if (
                same
                and not _is_monthly(p)
                and of_it(p.amount, p.tracked_from)
                and any(d.month == k for d in planned_occurrences(p, self.month, end))
            ):
                out += p.amount
        return out

    def _planned_once(self, s: RecurringSeries, due: date, last: CountedRow) -> bool:
        """The user already planned that charge by itself, as a one-off item. A monthly one, only
        if they linked it: something once of the same amount is an extra pay, not the salary."""
        once = self.once
        if s.periodicity == "monthly":
            return (s.direction, s.key, s.currency, month_start(due)) in once.linked
        if (s.direction, s.key[1], month_start(due)) in once.texts:
            return True
        margin = timedelta(days=LINK_MAX_DAYS)
        dates = once.dates[s.direction]
        near = once.items[s.direction][
            bisect_left(dates, due - margin) : bisect_right(dates, due + margin)
        ]
        value = abs(last.amount_base)
        charge = None
        for p, low, high in near:
            if not low <= value <= high or s.key[1] in self.item_keys[p.id]:
                continue
            if charge is None or charge.currency != p.currency:
                charge = replace(last, on=due, amount=last.amount_base, currency=p.currency)
            if link_relation(p, p.first_due, charge, self.data.categories):
                return True
        return False

    # -- receipts

    def receipts(self, start: date, end: date) -> list[Receipt]:
        """Everything with a date in [start, end], by date."""
        data = self.data
        out: list[Receipt] = []
        for n, s in enumerate(self.series):
            until = self.replaced.get(n)
            if s.possible or until == date.min:
                continue
            last = self.by_id[s.charges[-1].movement_id]
            for due in s.dues(start, end):
                if until is not None and due >= until:
                    break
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
                            monthly=s.periodicity == "monthly",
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
                    monthly=_is_monthly(p),
                )
                for due in planned_occurrences(p, start, end)
            ]
        monthly = _monthly_loans(data.loans)
        for x in data.loans:
            if not start <= x.due <= end:
                continue
            each = x.ref[1] == "installment" and x.ref[0] in monthly
            ref = ":".join(map(str, x.ref))
            keys = frozenset(self.loan_keys.get(x.ref[0], ()))
            out.append(
                Receipt(
                    "loan", ref, "expense", data.interest_category, x.due, x.interest,
                    x.principal, x.account_id, keys, monthly=each,
                )
            )  # fmt: skip
            if x.fee:
                out.append(
                    Receipt(
                        "loan", ref, "expense", data.fees_category, x.due, x.fee,
                        account_id=x.account_id, keys=keys, part="fee", monthly=each,
                    )
                )  # fmt: skip
        out.sort(key=lambda r: (r.due, r.source, r.ref, r.part))
        return out

    # -- what the user decided

    def accepted(
        self, month: date
    ) -> tuple[dict[Line, AcceptedAmount], dict[Line, Money], Money | None]:
        """What is in force in `month`: (the decision of each line, that of the month alone,
        contingency). The last one wins; of the same month, the whole over what was accepted
        besides the bills."""
        lines: dict[Line, AcceptedAmount] = {}
        alone: dict[Line, Money] = {}
        contingency: Money | None = None
        for a in sorted(self.data.accepted, key=lambda a: (a.valid_from, a.kind != "usual")):
            if a.valid_from > month:
                break
            if a.kind == "contingency":
                contingency = a.amount
            elif self.top(a.category_id) != a.category_id:  # no longer a first level
                continue
            elif a.kind != "month":
                lines[(a.category_id, a.direction)] = a
            elif a.valid_from == month:
                alone[(a.category_id, a.direction)] = a.amount
        return lines, alone, contingency


def _monthly_loans(loans: Iterable[LoanCharge]) -> set[int]:
    """The loans with an installment each month: that of a quarterly one is not of every month."""
    dues: dict[int, list[date]] = defaultdict(list)
    for x in loans:
        if x.ref[1] == "installment":
            dues[x.ref[0]].append(x.due)
    out: set[int] = set()
    for loan, found in dues.items():
        months = sorted({(d.year * 12 + d.month) for d in found})
        steps = [b - a for a, b in pairwise(months)]
        if not steps or min(steps) == 1:
            out.add(loan)
    return out


def is_extra_pay(paid: Money, base: Money) -> bool:
    over = paid - base
    return over > EXTRA_PAY_OVER * base and over > EXTRA_MIN


# ---------------------------------------------------------------- the estimate


@in_calc_context
def analyse(data: EstimateInput) -> Analysis:
    """The slow part, once for `estimate_of`, `series_of` and `pace_of`. It is only read."""
    return Analysis(data)


def estimate(data: EstimateInput) -> Estimate:
    return estimate_of(analyse(data))


@in_calc_context
def estimate_of(a: Analysis) -> Estimate:
    """The months from that of `data.today` on, one by one (SPEC 16.3.2)."""
    data = a.data
    months = tuple(add_months(a.month, k) for k in range(data.months))
    receipts = a.receipts(a.month, month_end(months[-1]))
    by_line = _sum_by(
        (((a.top(r.category_id), r.direction), month_start(r.due)), r.amount) for r in receipts
    )
    monthly_by_line = _sum_by(
        (((a.top(r.category_id), r.direction), month_start(r.due)), r.amount)
        for r in receipts
        if r.monthly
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
        *(line for decided, alone, _ in accepted_now for line in (*decided, *alone)),
    }
    ordered = sorted(keys, key=lambda x: (x[1] != "income", x[0] is None, x[0] or 0))
    for month, (decided, alone, contingency) in zip(months, accepted_now, strict=True):
        contingencies.append(a.contingency if contingency is None else contingency)
        for line in ordered:
            proposed = usual = a.usual_in(line, month)
            dated = by_line.get((line, month), ZERO)
            monthly = monthly_by_line.get((line, month), ZERO)
            more = special.get((line, month.month), ZERO)
            choice = decided.get(line)
            if choice is not None:
                usual = choice.amount
                if choice.kind == "total":
                    usual = max(ZERO, usual - monthly)
            only = alone.get(line)
            if only is not None:
                usual = max(ZERO, only - dated - more)
            lines.append(
                EstimateLine(
                    line[0],
                    line[1],
                    month,
                    dated,
                    usual,
                    more,
                    proposed,
                    choice is not None or only is not None,
                    monthly,
                    None if choice is None else "usual" if choice.kind == "usual" else "total",
                    None if choice is None else choice.amount,
                    only,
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
        accepted_now[0][2] is not None,
        a.unloaded,
        a.truncated,
        tuple(x for x in data.one_offs if x.month in months),
        tuple(a.monthly_guesses),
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
        "expense": sum(
            (
                *found.contingency_by_month[: len(year)],
                *(x.amount for x in found.one_offs if x.month in year),
            ),
            ZERO,
        ),
    }
    for x in found.lines:
        if x.month in year:
            out[x.direction] += x.usual + x.special
    for r in found.receipts:
        if r.source == "series" and month_start(r.due) in year:
            out[r.direction] += r.amount
    return out["income"] / Decimal(len(year)), out["expense"] / Decimal(len(year))


def recurring_series(data: EstimateInput) -> tuple[RecurringSeries, ...]:
    return series_of(analyse(data))


@in_calc_context
def series_of(a: Analysis) -> tuple[RecurringSeries, ...]:
    """What repeats and is still alive, also what a planned item or a loan already counts."""
    return tuple(s for s in a.series if s.alive(a.data.today))


# ---------------------------------------------------------------- the pace of a month


class _Curve:
    """F(c, d): the part of the usual spending of a line that is usually done at the end of day
    `d` of a month of `days` days, the mean of its months. Between 0 and 1, and never less than
    the day before, though a refund takes the spending down."""

    def __init__(self, rows: Sequence[CountedRow], a: Analysis) -> None:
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
    truncated: bool


def _match(
    a: Analysis, rows: Sequence[CountedRow], receipts: Sequence[Receipt], today: date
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
    items = {p.id: p for p in data.items}
    truncated = False
    for same_month in (False, True):
        pairs: list[tuple[int, Decimal, date, int, int]] = []
        left = MATCH_PAIR_BUDGET
        for n, x in enumerate(receipts):
            if n in paid or not x.keys:
                continue
            if left <= 0:
                truncated = True
                break
            planned = items.get(int(x.ref)) if x.source == "planned" else None
            exact = planned is not None and not _is_monthly(planned)
            theirs = {i for key in x.keys for i in texts.get((x.direction, key), ())}
            left -= len(theirs)
            for movement in theirs - used:
                r = by_id[movement]
                gap = abs((r.on - x.due).days)
                chosen = data.months_chosen.get(movement)
                near = gap <= LATE_DAYS if chosen is None else chosen == month_start(x.due)
                if near or (same_month and month_of_row[movement] == month_start(x.due)):
                    differs = abs(r.value - x.amount - x.principal)
                    # a yearly charge of a shop is not any purchase in it; it may cost more
                    margin = ITEM_PAID_TOL if r.value < x.amount else ITEM_RISE_TOL
                    if exact and differs > margin * x.amount:
                        continue
                    pairs.append((gap, differs, x.due, n, movement))
        for _, _, _, n, movement in sorted(pairs):
            if movement not in used and n not in paid:
                settle(n, movement, by_id[movement].on)
    # what the forecast would propose to link with a planned date has paid it
    index = _RowIndex(
        r
        for r in rows
        if r.movement_id not in used
        and r.movement_id not in data.loans_paid
        and r.movement_id not in data.item_links
    )
    proposed = sorted(
        (gap, abs(r.value - x.amount), x.due, n, r.movement_id)
        for n, x in enumerate(receipts)
        if x.source == "planned" and n not in paid
        for gap, r in index.of_item(items[int(x.ref)], x.due, data.categories)
    )
    for _, _, _, n, movement in proposed:
        if movement not in used and n not in paid:
            settle(n, movement, by_id[movement].on)
    for n, x in enumerate(receipts):
        if x.source == "planned" and n not in paid:
            for r in a._like_item(items[int(x.ref)], x.due, index):
                if r.movement_id not in used:
                    settle(n, r.movement_id, r.on)
                    break
    return _Paid(month_of_row, paid, used, truncated or index.truncated)


def _pays_apart(
    a: Analysis, months: Iterable[date]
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


def month_pace(data: PaceInput) -> MonthPace:
    a = analyse(data.plan)
    return pace_of(a, estimate_of(a), data.month, data.today)


@in_calc_context
def pace_of(a: Analysis, plan: Estimate, month: date, today: date) -> MonthPace:
    """What has been spent, what is usual by now and how the month will end (SPEC 16.3.4)."""
    data = PaceInput(a.data, month, today)
    month = month_start(month)
    if month not in plan.months:
        raise ValueError("month outside the plan")
    end = month_end(month)
    days = end.day
    # nothing older pays what is due around the month, unless the user chose so
    since = add_months(month, -2)
    chosen = data.plan.months_chosen
    past = [r for r in data.plan.rows if r.on <= data.today]
    rows = [r for r in past if r.on >= since or r.movement_id in chosen]
    # income set apart as extraordinary pays nothing that was expected and is not in the budget,
    # unless the user planned it
    gifts = [
        r
        for r in rows
        if r.extraordinary and r.side == "income" and r.movement_id not in data.plan.item_links
    ]
    given = {r.movement_id for r in gifts}
    if given:
        rows = [r for r in rows if r.movement_id not in given]
    gifts = [r for r in gifts if a.month_of_row(r) == month]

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
    to_come: dict[Line, Decimal] = defaultdict(lambda: ZERO)
    dated_of: dict[Line, list[Receipt]] = defaultdict(list)
    for n, x in enumerate(receipts):
        if month_start(x.due) != month:
            continue
        due_here.append(x)
        line_of_x = (a.top(x.category_id), x.direction)
        dated_of[line_of_x].append(x)
        if n not in settled:
            late = seen(x.account_id) - x.due > timedelta(days=LATE_DAYS)
            (missing if late else pending).append(x)
            if not late:
                to_come[line_of_x] += x.amount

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
        dated = dated_of.get(key, [])
        free = sum((r.value for r in mine if r.movement_id not in paid.movements), ZERO)
        # of a special month, what the spending over the usual has not used up yet
        left = min(extra * (ONE - elapsed), max(ZERO, extra - max(ZERO, free - usual * elapsed)))
        lines.append(
            PaceLine(
                key[0],
                key[1],
                spent,
                ZERO if line is None else line.budget,
                sum((x.amount for x in dated if x.due <= seen(x.account_id)), ZERO)
                + (usual + extra) * elapsed,
                spent + to_come[key] + usual * (ONE - elapsed) + left,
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

    one_offs: list[OneOffPace] = []
    for item in plan.one_offs:
        if item.month != month:
            continue
        theirs = [a.apart[i] for i in sorted(item.movements) if i in a.apart]
        theirs = [r for r in theirs if r.on <= today]
        gone_on = sum((r.value for r in theirs), ZERO)
        one_offs.append(
            OneOffPace(
                item.id,
                item.amount,
                gone_on,
                gone_on if today > end else max(gone_on, item.amount),
                tuple(r.movement_id for r in theirs),
            )
        )

    def total(direction: Direction) -> PaceTotal:
        found = [x for x in lines if x.direction == direction]
        apart_here = one_offs if direction == "expense" else []
        if direction == "expense":
            found.append(contingency)
        apart_spent = sum((x.spent for x in apart_here), ZERO)
        return PaceTotal(
            sum((x.spent for x in found), ZERO) + apart_spent,
            sum((x.budget for x in found), ZERO) + sum((x.amount for x in apart_here), ZERO),
            sum((x.normal for x in found), ZERO) + apart_spent,
            sum((x.closing for x in found), ZERO) + sum((x.closing for x in apart_here), ZERO),
        )

    repaid = sum(
        (
            x.principal
            for movement, x in data.plan.loans_paid.items()
            if x.on <= data.today
            and (
                chosen.get(movement)
                or month_start(x.due if abs((x.on - x.due).days) <= LATE_DAYS else x.on)
            )
            == month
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
                r.movement_id in apart or r.movement_id in given,
                r.movement_id in paid.movements,
            )
            for r in [*here, *gifts]
        ),
        tuple(pending),
        tuple(missing),
        plan.provisional,
        tuple(r.movement_id for r in here if r.movement_id in a.assumed),
        a.truncated or paid.truncated,
        tuple(one_offs),
        sum((r.value for r in gifts), ZERO),
    )
