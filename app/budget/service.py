"""The budget of the month (SPEC 16.3.5 and 16.3.14): the amount of each category, the items of
one month, the answers to the questions, the limits, the month a movement counts in and the plan
kept of a finished month. The figures come from `BudgetEstimates`; only what the user decides is
written.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_CEILING, Decimal
from itertools import pairwise
from typing import Any, Final, cast

from sqlalchemy import REAL, func, select
from sqlalchemy import cast as sql_cast
from sqlalchemy.orm import Session, sessionmaker

from app.budget.estimates import BudgetEstimates
from app.cashflow.categories import Categories
from app.cashflow.counted import TextKey, counted_condition
from app.cashflow.errors import CashflowDomainError
from app.cashflow.keys import text_key
from app.core.calc.budget import (
    MIN_MONTHS,
    WARNING_OVER,
    Estimate,
    EstimateLine,
    MonthPace,
    PaceLine,
    Receipt,
)
from app.core.calc.cashflow import add_months, month_end, month_start
from app.core.calc.model import Direction
from app.core.calc.numeric import calc_context
from app.core.calc.recurring import RecurringSeries
from app.core.roles import require_admin, require_viewer
from app.core.types import SYSTEM_ACTOR, Actor
from app.db import models as m
from app.db.audit import acting_as
from app.db.repository import balance_date, base_currency
from app.forecast.present import money, month_text
from app.logging import log_event

_log = logging.getLogger("caudal.budget")

ZERO: Final = Decimal(0)
ONE: Final = Decimal(1)
CENT: Final = Decimal("0.01")
FIXED_SHARE: Final = Decimal("0.7")  # of a category of bills (SPEC 16.3.14)
SLIDER_STEP: Final = Decimal(50)
CHART_BACK: Final = 6  # months before the current one on the charts
MAX_ONE_OFFS: Final = 500
MAX_CANDIDATES: Final = 80  # expenses to choose for an item of one month
EARLIER_MONTHS: Final = 6  # a trip is often paid long before: the largest expenses of those
MAX_EARLIER: Final = 40
MAX_NAME: Final = 60
BEHIND_DAYS: Final = 5  # without data of an account: it is said on the month
MONTHS_BACK: Final = 24
MONTHS_AHEAD: Final = 11
TOTAL: Final = m.BudgetLineKind.TOTAL
MONTH: Final = m.BudgetLineKind.MONTH
CONTINGENCY: Final = m.BudgetLineKind.CONTINGENCY
LIMIT: Final = m.BudgetLineKind.LIMIT
VERSION_SETTING: Final = "budget_version"  # of what is stored, for `app.budget.upgrade`

# category (first level; None: unclassified) and side
Key = tuple[int | None, Direction]


def budget_version(session: Session) -> int:
    row = session.get(m.Setting, VERSION_SETTING)
    return int(row.value) if row is not None and row.value.isdigit() else 0


class BudgetError(CashflowDomainError):
    """A refused budget request; `code` is a closed ``E_*`` code."""


@dataclass(frozen=True)
class LineInput:
    category_id: int | None
    direction: Direction
    kind: str  # "total" or "contingency"
    amount: Decimal


def _cents(value: Decimal) -> Decimal:
    with calc_context():
        return value.quantize(CENT)  # ROUND_HALF_EVEN, the context of the calculations


def _text(value: Decimal) -> str:
    return money(value) or "0.00"


def _plan_order(key: tuple[Any, str]) -> tuple[bool, int]:
    return not isinstance(key[0], int), key[0] if isinstance(key[0], int) else 0


class BudgetService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        secret: bytes,
        estimates: BudgetEstimates,
        categories: Categories,
        today: Callable[[], date],
        text_key_of: TextKey = text_key,
    ) -> None:
        self._factory = factory
        self._secret = secret
        self._text_key_of = text_key_of
        self._estimates = estimates
        self._categories = categories
        self._today = today

    # ------------------------------------------------------------------ reading

    def accepted_any(self, actor: Actor) -> bool:
        require_viewer(actor)
        with self._factory() as session:
            return self._first_accepted(session) is not None

    def current_month(self) -> date:
        return month_start(self._today())

    def month(self, actor: Actor, month: date) -> dict[str, Any]:
        """The month: one result, what each category takes of its amount and how it is going."""
        require_viewer(actor)
        today = self._today()
        current = month_start(today)
        month = self._checked(month, current)
        pace = self._estimates.pace(actor, month)
        found = self._estimates.estimate(actor)
        series = self._estimates.series(actor)
        past = month < current
        with self._factory() as session:
            parents = self._parents(session)
            currency = base_currency(session)
            saved = self._saved(session, month) if past else None
            accounts = self._accounts(session, today) if month == current else []
            accepted = self._first_accepted(session) is not None
            unconverted = self._unconverted(session)
            names = self._one_off_names(session)
            unclassified = self._unclassified(session, pace)
        budget = self._plan_of(pace, saved)
        planned: dict[Key, EstimateLine] = {
            (x.category_id, x.direction): x for x in _month_lines(found, month)
        }
        # an old month is shown as the categories are today
        fixed = {(x.category_id, x.direction) for x in _month_lines(found, current) if _is_fixed(x)}
        views = self._due_views(pace, series, parents) if not past else {}
        extras = {} if past else self._extras(found, month, series, parents)
        lines: list[dict[str, Any]] = []
        pace_lines = {(x.category_id, x.direction): x for x in pace.lines}
        for key in sorted({*pace_lines, *budget}, key=_plan_order):
            if key[1] != "expense" or isinstance(key[0], str):
                continue
            line = self._line(
                cast(Key, key), pace_lines.get(cast(Key, key)), budget.get(key, ZERO), past
            )
            if not line.pop("shown"):
                continue
            if key[0] is None and line["budget"] == "0.00":
                continue  # what is not classified has no glass of its own: it is said in a line
            self._describe(line, planned.get(cast(Key, key)), views, extras, fixed)
            lines.append(line)
        contingency = self._line(
            (None, "expense"), pace.contingency, budget.get(("contingency", "expense"), ZERO),
            past, warn=False,
        )  # fmt: skip
        contingency.pop("shown")
        contingency |= {"kind": "contingency", "fixed": False, "pending": None, "more": None}
        one_offs = [
            {
                "kind": "one_off",
                "id": x.id,
                "name": names.get(x.id, ""),
                "fixed": False,
                "pending": None,
                "more": None,
                **self._state(
                    _cents(x.spent), _cents(x.amount), _cents(x.closing), _cents(x.spent), past
                ),
            }
            for x in pace.one_offs
        ]
        result = self._result(pace, budget, past, month > current)
        principal = pace.principal
        repaid_budget = budget.get(("principal", "expense"), principal.budget)
        repaid = principal.spent if past else principal.closing
        return {
            "currency": currency,
            "month": month_text(month),
            "today": today,
            "current": month == current,
            "past": past,
            "future": month > current,
            "saved": saved is not None,
            "prev": month_text(add_months(month, -1))
            if month > add_months(current, -MONTHS_BACK)
            else None,
            "next": month_text(add_months(month, 1))
            if month < add_months(current, MONTHS_AHEAD)
            else None,
            "accepted": accepted,
            "unconverted": unconverted,
            "too_short": found.history_months < MIN_MONTHS,
            "history_months": found.history_months,
            "provisional": pace.provisional,
            "unloaded_months": found.unloaded_months,
            "truncated": pace.truncated,
            "result": result,
            "chart": self._savings(actor, month, current),
            "lines": lines,
            "contingency": contingency,
            "one_offs": one_offs,
            "unclassified": unclassified,
            "principal": _text(repaid) if repaid or repaid_budget else None,
            # it came in, but it is in none of the figures above
            "monthly_guesses": len(found.monthly_guesses) if month == current else 0,
            "extra_income": _text(pace.extra_income) if pace.extra_income else None,
            "accounts": [x for x in accounts if (today - x["until"]).days > BEHIND_DAYS],
        }

    def _describe(
        self,
        line: dict[str, Any],
        planned: EstimateLine | None,
        views: Mapping[Key, list[dict[str, Any]]],
        extras: Mapping[Key, dict[str, Any]],
        fixed: Collection[Key] = (),
    ) -> None:
        """Whether the category is of bills, what is still to come and why it costs more."""
        key: Key = (line["category_id"], line["direction"])
        coming = views.get(key, [])
        line |= {
            "kind": "category",
            "fixed": key in fixed,
            "pending": {
                "amount": _text(sum((Decimal(x["amount"]) for x in coming), ZERO)),
                "due": coming[0]["due"],
            }
            if coming
            else None,
            "more": extras.get(key),
            "alone": planned is not None and planned.alone is not None,
        }

    def _due_views(
        self,
        pace: MonthPace,
        series: Sequence[RecurringSeries],
        parents: Mapping[int, int | None],
    ) -> dict[Key, list[dict[str, Any]]]:
        """The bills still to come of each category, by date."""
        out: dict[Key, list[dict[str, Any]]] = {}
        for r, view in zip(pace.pending, self._receipt_views(pace.pending, series), strict=True):
            out.setdefault((_top(parents, r.category_id), r.direction), []).append(view)
        return out

    def _extras(
        self,
        found: Estimate,
        month: date,
        series: Sequence[RecurringSeries],
        parents: Mapping[int, int | None],
    ) -> dict[Key, dict[str, Any]]:
        """What each category has this month on top of a normal one, and why. Nothing when the
        user chose the amount of this month alone and it is not more."""
        dated = [r for r in found.receipts if month_start(r.due) == month and not r.monthly]
        why: dict[Key, list[dict[str, Any]]] = {}
        for r, view in zip(dated, self._receipt_views(dated, series), strict=True):
            why.setdefault((_top(parents, r.category_id), r.direction), []).append(view)
        out: dict[Key, dict[str, Any]] = {}
        for x in _month_lines(found, month):
            more = _cents(x.budget) - _cents(x.normal)
            if more > 0 and _cents(x.extra) > 0:
                key: Key = (x.category_id, x.direction)
                out[key] = {
                    "amount": _text(more),
                    "normal": _text(_cents(x.normal)),
                    "receipts": why.get(key, []),
                    # seen in the same month of other years
                    "seasonal": x.special > 0,
                }
        return out

    @staticmethod
    def _result(
        pace: MonthPace, budget: Mapping[tuple[Any, str], Decimal], past: bool, future: bool
    ) -> dict[str, Any]:
        """The one figure of the month: what is saved. A budget beyond the income is a decision to
        spend it: then the budget gives it, or the pace if it is worse."""
        with calc_context():
            planned = sum(
                (v for (k, side), v in budget.items() if side == "expense" and k != "principal"),
                ZERO,
            ) + sum((_cents(x.amount) for x in pace.one_offs), ZERO)
            spent = _cents(pace.expense.spent)
            income = _cents(pace.income.spent if past else pace.income.closing)
            closing = spent if past else _cents(pace.expense.closing)
            plan, going = income - planned, income - closing
            by_plan = future or (not past and plan < 0 and plan <= going)
            saving = plan if by_plan else going
        return {
            "saving": _text(saving),
            "by_plan": by_plan,
            "plan": _text(plan),
            "pace": _text(going),
            "gap": _text(saving - plan),
            "income": _text(income),
            "planned": _text(planned),
            "spent": _text(spent),
            "expense": _text(income - saving),
            "left": _text(max(ZERO, income - saving - spent)),
        }

    def _month_saving(self, actor: Actor, month: date, current: date) -> dict[str, Any]:
        pace = self._estimates.pace(actor, month)
        past = month < current
        budget = self._plan_of(pace, None)
        return self._result(pace, budget, past, month > current)

    def _savings(self, actor: Actor, month: date, current: date) -> list[dict[str, Any]]:
        """What is saved in the six months before the current one, in it and in the next. For a
        month outside them, those around it."""
        first = add_months(current, -CHART_BACK)
        if month < first:
            first = month
        elif month > add_months(current, 1):
            first = add_months(month, -CHART_BACK - 1)
        oldest = add_months(current, -MONTHS_BACK)
        out = []
        for k in range(CHART_BACK + 2):
            at = add_months(first, k)
            if at < oldest or at > add_months(current, MONTHS_AHEAD):
                continue
            out.append(
                {
                    "month": month_text(at),
                    "saving": self._month_saving(actor, at, current)["saving"],
                    "current": at == current,
                    "future": at > current,
                    "shown": at == month,
                }
            )
        return out

    def adjust(self, actor: Actor) -> dict[str, Any]:
        """The amounts of a normal month, one by one, with what is usual. The first time, what
        Caudal proposes."""
        require_viewer(actor)
        month = self.current_month()
        found = self._estimates.estimate(actor)
        with self._factory() as session:
            currency = base_currency(session)
            accepted = self._first_accepted(session) is not None
            unconverted = self._unconverted(session)
            known = {
                (x.id, x.kind.value)
                for x in session.scalars(
                    select(m.Category).where(
                        m.Category.parent_id.is_(None),
                        m.Category.archived_at.is_(None),
                        m.Category.kind == m.CategoryKindEnum.EXPENSE,
                    )
                )
            }
        rows: dict[str, list[dict[str, Any]]] = {"income": [], "daily": [], "fixed": [], "rest": []}
        totals = {"income": ZERO, "expense": ZERO}
        seen: set[tuple[int | None, str]] = set()
        for line in _month_lines(found, month):
            normal, usual = _cents(line.normal), _cents(line.normal_proposed)
            seen.add((line.category_id, line.direction))
            if not normal and not usual:
                known.add((line.category_id or 0, line.direction))
                seen.discard((line.category_id, line.direction))
                continue
            totals[line.direction] += normal
            where = (
                "income" if line.direction == "income" else "fixed" if _is_fixed(line) else "daily"
            )
            rows[where].append(self._adjust_row(line.category_id, line.direction, normal, usual))
        rows["rest"] = [
            self._adjust_row(category_id, "expense", ZERO, ZERO)
            for category_id, side in sorted(known)
            if side == "expense" and category_id and (category_id, side) not in seen
        ]
        for name in ("income", "daily", "fixed"):
            rows[name].sort(key=lambda x: (-Decimal(x["usual"]), x["category_id"] or 0))
        reserve = _cents(found.contingency_by_month[0])
        totals["expense"] += reserve
        contingency = self._adjust_row(None, "expense", reserve, _cents(found.contingency))
        contingency["kind"] = "contingency"
        return {
            "currency": currency,
            "month": month_text(month),
            "first": not accepted,
            "unconverted": unconverted,
            "history_months": found.history_months,
            "too_short": found.history_months < MIN_MONTHS,
            "provisional": found.provisional,
            "unloaded_months": found.unloaded_months,
            "truncated": found.truncated,
            **rows,
            "contingency": contingency,
            "totals": {k: _text(v) for k, v in totals.items()},
            "saving": _text(totals["income"] - totals["expense"]),
        }

    @staticmethod
    def _adjust_row(
        category_id: int | None, direction: str, normal: Decimal, usual: Decimal
    ) -> dict[str, Any]:
        return {
            "category_id": category_id,
            "direction": direction,
            "kind": "total",
            "amount": _text(normal),
            "usual": _text(usual),
            "max": _slider_max(max(normal, usual)),
        }

    def questions(self, actor: Actor) -> dict[str, Any]:
        """What was seen only one year, to ask, and what the user answered."""
        require_viewer(actor)
        found = self._estimates.estimate(actor)
        series = self._estimates.series(actor)
        with self._factory() as session:
            currency = base_currency(session)
        return {
            "currency": currency,
            "possible": self._questions(found, series),
            "answered": self._answers(series),
        }

    def category(
        self, actor: Actor, month: date, category_id: int | None, direction: Direction
    ) -> dict[str, Any]:
        """One category in a month: subcategories, movements and the figures of its chart."""
        require_viewer(actor)
        today = self._today()
        current = month_start(today)
        month = self._checked(month, current)
        pace = self._estimates.pace(actor, month)
        found = self._estimates.estimate(actor)
        series = self._estimates.series(actor)
        planned = next(
            (
                x
                for x in _month_lines(found, month)
                if (x.category_id, x.direction) == (category_id, direction)
            ),
            None,
        )
        with self._factory() as session:
            parents = self._parents(session)
            if category_id is not None and (
                category_id not in parents or parents[category_id] is not None
            ):
                raise BudgetError("E_NOT_FOUND")
            currency = base_currency(session)
            limits = self._limits(session, month)
            saved = self._saved(session, month) if month < current else None
            key: Key = (category_id, direction)
            budget = self._plan_of(pace, saved).get(key, ZERO)
            mine = [
                x
                for x in pace.movements
                if not x.extraordinary
                and x.direction == direction
                and _top(parents, x.category_id) == category_id
            ]
            movements = self._movement_views(session, [x.movement_id for x in mine])
            subcategories = (
                list(
                    session.scalars(
                        select(m.Category.id)
                        .where(
                            m.Category.parent_id == category_id,
                            m.Category.archived_at.is_(None),
                        )
                        .order_by(m.Category.sort_order, m.Category.id)
                    )
                )
                if category_id is not None
                else []
            )
        by_id = {x.movement_id: x for x in mine}
        for view in movements:
            counted = by_id[view["id"]]
            view["value"] = _text(counted.value)
            view["receipt"] = counted.receipt
        line = next((x for x in pace.lines if (x.category_id, x.direction) == key), None)
        past = month < current
        shown = self._line(key, line, budget, past)
        shown.pop("shown")
        spent: dict[int | None, Decimal] = {}
        with calc_context():
            for x in mine:
                spent[x.category_id] = spent.get(x.category_id, ZERO) + x.value
        rows = []
        if direction == "expense":
            for ident in subcategories:
                limit = limits.get(ident)
                used = spent.get(ident, ZERO)
                rows.append(
                    {
                        "category_id": ident,
                        "spent": _text(used),
                        "limit": None if limit is None else _text(limit),
                        "over": limit is not None and used > limit,
                    }
                )

        def of_it(receipts: Sequence[Receipt]) -> list[Receipt]:
            return [r for r in receipts if (_top(parents, r.category_id), r.direction) == key]

        extras = {} if past else self._extras(found, month, series, parents)
        self._describe(shown, planned, {}, extras)
        usual = ZERO if planned is None else _cents(planned.normal_proposed)
        return {
            "currency": currency,
            "month": month_text(month),
            "category_id": category_id,
            "direction": direction,
            "current": month == current,
            "past": past,
            "future": month > current,
            "kind": "category",
            "line": shown,
            "result": self._result(pace, self._plan_of(pace, saved), past, month > current),
            "usual": _text(usual),
            "normal": _text(ZERO if planned is None else _cents(planned.normal)),
            # the same month of the year before, for one that costs more
            "year_ago": self._year_ago(actor, month, key) if shown["more"] else None,
            "history": self._history(actor, month, current, key),
            "subcategories": rows,
            "direct": _text(spent.get(category_id, ZERO)),
            "movements": movements,
            "pending": [] if past else self._receipt_views(of_it(pace.pending), series),
            "missing": self._receipt_views(of_it(pace.missing), series),
            "questions": [
                q
                for q in (self._questions(found, series) if month >= current else [])
                if q["direction"] == direction and _top(parents, q["category_id"]) == category_id
            ],
            "chart": self._chart(month, today, line, budget, mine),
            "slider_max": _slider_max(max(budget, usual, _cents(line.spent) if line else ZERO)),
        }

    def reserve(self, actor: Actor, month: date) -> dict[str, Any]:
        """What is kept for the unexpected: its amount and what has been set apart."""
        require_viewer(actor)
        today = self._today()
        current = month_start(today)
        month = self._checked(month, current)
        pace = self._estimates.pace(actor, month)
        found = self._estimates.estimate(actor)
        past = month < current
        with self._factory() as session:
            currency = base_currency(session)
            saved = self._saved(session, month) if past else None
            plan = self._plan_of(pace, saved)
            movements = self._movement_views(
                session,
                [
                    x.movement_id
                    for x in pace.movements
                    if x.extraordinary and x.direction == "expense"
                ],
            )
        values = {x.movement_id: x.value for x in pace.movements}
        for view in movements:
            view["value"] = _text(values[view["id"]])
        budget = plan.get(("contingency", "expense"), ZERO)
        shown = self._line((None, "expense"), pace.contingency, budget, past, warn=False)
        shown.pop("shown")
        usual = _cents(found.contingency)
        return {
            "currency": currency,
            "month": month_text(month),
            "category_id": None,
            "direction": "expense",
            "current": month == current,
            "past": past,
            "future": month > current,
            "kind": "contingency",
            "line": {**shown, "more": None, "fixed": False},
            "result": self._result(pace, plan, past, month > current),
            "usual": _text(usual),
            "normal": _text(budget),
            "history": self._history(actor, month, current, None),
            "movements": movements,
            "pending": [],
            "missing": [],
            "questions": [],
            "subcategories": [],
            "slider_max": _slider_max(max(budget, usual)),
        }

    def _history(
        self, actor: Actor, month: date, current: date, key: Key | None
    ) -> list[dict[str, Any]]:
        """What was spent in the six months before (of the current one, for one to come). `None`:
        the unexpected."""
        out = []
        for k in range(CHART_BACK, 0, -1):
            at = add_months(min(month, current), -k)
            if at < add_months(current, -MONTHS_BACK - CHART_BACK):
                continue
            pace = self._estimates.pace(actor, at)
            if key is None:
                value = pace.contingency.spent
            else:
                value = next(
                    (x.spent for x in pace.lines if (x.category_id, x.direction) == key), ZERO
                )
            out.append({"month": month_text(at), "value": _text(max(ZERO, _cents(value)))})
        return out

    def _year_ago(self, actor: Actor, month: date, key: Key) -> str | None:
        at = add_months(month, -12)
        pace = self._estimates.pace(actor, at)
        value = next((x.spent for x in pace.lines if (x.category_id, x.direction) == key), ZERO)
        return _text(value) if value > 0 else None

    def one_off(self, actor: Actor, item_id: int | None, month: date) -> dict[str, Any]:
        """An item of one month, or the form of a new one, with the expenses that may be its own:
        those of its month and of the current one that are not a bill, and the largest of the
        months before."""
        require_viewer(actor)
        today = self._today()
        current = month_start(today)
        with self._factory() as session:
            currency = base_currency(session)
            row = None if item_id is None else session.get(m.BudgetOneOff, item_id)
            if item_id is not None and row is None:
                raise BudgetError("E_NOT_FOUND")
            item = (
                None
                if row is None
                else {"id": row.id, "name": row.name, "amount": _text(row.amount)}
            )
            if row is not None:
                month = row.month
            chosen = set(
                session.scalars(
                    select(m.BudgetOneOffMovement.movement_id).where(
                        m.BudgetOneOffMovement.one_off_id == item_id
                    )
                )
            )
        month = self._checked(month, current)
        past = month < current
        pace = self._estimates.pace(actor, month)
        with self._factory() as session:
            saved = self._saved(session, month) if past else None
        values: dict[int, Decimal] = {}
        largest: list[int] = []
        for at in {min(month, current), current} if month >= current else {month}:
            for x in self._estimates.pace(actor, at).movements:
                if x.direction == "expense" and not x.receipt and x.value > 0:
                    values[x.movement_id] = x.value
        if month >= current:
            earlier = self._estimates.single_expenses(
                actor, add_months(current, -EARLIER_MONTHS), current
            )
            largest = sorted(earlier, key=lambda i: (-earlier[i], -i))[:MAX_EARLIER]
            values |= {i: earlier[i] for i in largest if i not in values}
        with self._factory() as session:
            movements = self._movement_views(session, [*values, *chosen])
        for view in movements:
            view["chosen"] = view["id"] in chosen
            view["value"] = (
                _text(values[view["id"]])
                if view["id"] in values
                else _text(abs(Decimal(view["amount"])))
            )
        movements.sort(key=lambda x: (not x["chosen"], -x["date"].toordinal(), -x["id"]))
        # all the chosen ones: saving the form sends the whole list
        near = [x["id"] for x in movements if x["id"] not in chosen and x["id"] not in largest]
        shown = {*chosen, *largest, *near[:MAX_CANDIDATES]}
        mine = next((x for x in pace.one_offs if x.id == item_id), None)
        amount = ZERO if mine is None else _cents(mine.amount)
        return {
            "currency": currency,
            "month": month_text(month),
            "kind": "one_off",
            "item": item,
            "current": month == current,
            "past": past,
            "future": month > current,
            "months": [month_text(add_months(current, k)) for k in range(MONTHS_AHEAD + 1)],
            "line": None
            if mine is None
            else {
                **self._state(
                    _cents(mine.spent), amount, _cents(mine.closing), _cents(mine.spent), past
                ),
                "more": None,
                "fixed": False,
            },
            "result": self._result(pace, self._plan_of(pace, saved), past, month > current),
            "movements": [x for x in movements if x["id"] in shown],
            "slider_max": _slider_max(amount) if amount else "1500",
        }

    def loans_unlinked(self, actor: Actor) -> int:
        """The movements of this month that look like the payment of a loan and are not linked."""
        return len(self._estimates.pace(actor, self.current_month()).assumed_loans)

    def home(self, actor: Actor) -> dict[str, Any] | None:
        """For the Summary: what the month would save and the category that strays most. None until
        the user has accepted a budget."""
        require_viewer(actor)
        with self._factory() as session:
            if self._first_accepted(session) is None:
                return None
        month = self.current_month()
        pace = self._estimates.pace(actor, month)
        result = self._result(pace, self._plan_of(pace, None), False, False)
        with calc_context():
            over = [
                x
                for x in pace.lines
                if x.direction == "expense" and _over(_cents(x.closing), _cents(x.budget))
            ]
            worst = max(
                over, key=lambda x: (x.closing - x.budget, -(x.category_id or 0)), default=None
            )
        out: dict[str, Any] = {"month": month_text(month), **result, "worst": None}
        if worst is not None:
            names: dict[str, str | None] = {}
            for locale in ("es", "en"):
                tree = self._categories.tree(actor, locale, include_archived=True)
                names[locale] = next((c.name for c in tree if c.id == worst.category_id), None)
            with calc_context():
                excess = _cents(worst.closing) - _cents(worst.budget)
            out["worst"] = {
                "category_id": worst.category_id,
                "names": names,
                "excess": _text(excess),
            }
        return out

    # ------------------------------------------------------------------ writing

    def set_lines(self, actor: Actor, lines: Sequence[LineInput]) -> int:
        """The amounts of a normal month from the current one on. What does not change of what was
        already decided is left as it is."""
        require_admin(actor)
        month = self.current_month()
        found = self._estimates.estimate(actor)
        now = {(x.category_id, x.direction): x for x in _month_lines(found, month)}
        n = 0
        with acting_as(actor), self._factory.begin() as session:
            parents = self._parents(session)
            for line in lines:
                amount = _cents(line.amount)
                if line.kind == "contingency":
                    if line.category_id is not None or line.direction != "expense":
                        raise BudgetError("E_BUDGET_CATEGORY")
                    if found.contingency_accepted and amount == _cents(
                        found.contingency_by_month[0]
                    ):
                        continue
                    self._put(
                        session, None, "expense", CONTINGENCY, amount,
                        _origin(amount, _cents(found.contingency)), month,
                    )  # fmt: skip
                    n += 1
                    continue
                key: Key = (line.category_id, line.direction)
                self._check_category(session, line.category_id, line.direction, first=True)
                was = now.get(key)
                if was is not None and was.decided == "total" and amount == _cents(was.normal):
                    continue
                self._put_from(session, found, parents, key, amount)
                n += 1
        log_event(_log, logging.INFO, "budget.lines", n=n)
        return n

    def set_amount(
        self, actor: Actor, key: Key, month: date, amount: Decimal, *, alone: bool
    ) -> None:
        """All of a category in `month`: of that month alone, or from it on, where what the month
        has on top of a normal one is not part of the others. An amount between that of a normal
        month and that of this one only takes from what this one has on top, and one below a
        normal month is that of every month."""
        require_admin(actor)
        current = self.current_month()
        month = month_start(month)
        if not current <= month <= add_months(current, MONTHS_AHEAD) or (
            not alone and month != current
        ):
            raise BudgetError("E_MONTH_RANGE")
        found = self._estimates.estimate(actor)
        line = next(
            (x for x in _month_lines(found, month) if (x.category_id, x.direction) == key), None
        )
        amount = _cents(amount)
        extra = ZERO if line is None else line.extra
        with acting_as(actor), self._factory.begin() as session:
            self._check_category(session, key[0], key[1], first=True)
            self._delete(session, key, MONTH, since=month, until=month)
            with calc_context():
                if alone:
                    same = line is not None and amount == _cents(line.normal + extra)
                else:
                    usual = ZERO if line is None else line.normal
                    normal = _cents(
                        amount - extra if extra <= 0 else max(min(amount, usual), amount - extra)
                    )
                    same = amount == _cents(normal + extra)
                    self._put_from(session, found, self._parents(session), key, normal)
            if not same:
                self._put(session, key[0], key[1], MONTH, amount, m.BudgetOrigin.EDITED, month)
        log_event(_log, logging.INFO, "budget.amount", alone=alone)

    def set_reserve(self, actor: Actor, amount: Decimal) -> None:
        """What is kept each month for the unexpected, from the current one on."""
        self.set_lines(actor, [LineInput(None, "expense", "contingency", amount)])

    # ------------------------------------------------------------------ items of one month

    def add_one_off(
        self, actor: Actor, name: str, month: date, amount: Decimal, movements: Sequence[int]
    ) -> int:
        require_admin(actor)
        month = self._future(month)
        with acting_as(actor), self._factory.begin() as session:
            if (session.scalar(select(func.count(m.BudgetOneOff.id))) or 0) >= MAX_ONE_OFFS:
                raise BudgetError("E_BUDGET_ONE_OFF_LIMIT")
            row = m.BudgetOneOff(name=_name(name), month=month, amount=_cents(amount))
            session.add(row)
            session.flush()
            self._give(session, row.id, movements)
            ident = row.id
        log_event(_log, logging.INFO, "budget.one_off_add", n=len(movements))
        return ident

    def edit_one_off(
        self,
        actor: Actor,
        item_id: int,
        name: str,
        month: date | None,
        amount: Decimal,
        movements: Sequence[int],
    ) -> None:
        """With all its movements: those that are no longer in it go back to their category."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = session.get(m.BudgetOneOff, item_id)
            if row is None:
                raise BudgetError("E_NOT_FOUND")
            self._future(row.month)  # the plan of a month that has ended does not change
            if month is not None and month_start(month) != row.month:
                row.month = self._future(month)
            row.name = _name(name)
            row.amount = _cents(amount)
            self._give(session, item_id, movements)
        log_event(_log, logging.INFO, "budget.one_off_edit", n=len(movements))

    def delete_one_off(self, actor: Actor, item_id: int) -> None:
        """Its movements count again in their category."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = session.get(m.BudgetOneOff, item_id)
            if row is None:
                raise BudgetError("E_NOT_FOUND")
            self._give(session, item_id, [])
            session.delete(row)
        log_event(_log, logging.INFO, "budget.one_off_delete")

    def _future(self, month: date) -> date:
        month, current = month_start(month), self.current_month()
        if not current <= month <= add_months(current, MONTHS_AHEAD):
            raise BudgetError("E_MONTH_RANGE")
        return month

    @staticmethod
    def _give(session: Session, item_id: int, movements: Sequence[int]) -> None:
        """The movements of the item are exactly those. Each one is of one item only, and only an
        expense can be: nothing else leaves its category."""
        wanted = set(movements)
        mine = {
            x.movement_id: x
            for x in session.scalars(
                select(m.BudgetOneOffMovement).where(m.BudgetOneOffMovement.one_off_id == item_id)
            )
        }
        for ident, row in mine.items():
            if ident not in wanted:
                session.delete(row)
        session.flush()
        new = sorted(wanted - set(mine))
        if not new:
            return
        fit = set(
            session.scalars(
                select(m.Movement.id).where(
                    m.Movement.id.in_(new),
                    counted_condition(),
                    sql_cast(m.Movement.amount, REAL) < 0,
                    m.Movement.id.not_in(select(m.BudgetOneOffMovement.movement_id)),
                )
            )
        )
        if fit != set(new):
            raise BudgetError("E_BUDGET_ONE_OFF_MOVEMENT")
        session.add_all(m.BudgetOneOffMovement(movement_id=i, one_off_id=item_id) for i in new)

    def set_limit(self, actor: Actor, category_id: int, amount: Decimal | None) -> None:
        """A limit of a subcategory from the current month on; none or zero removes it."""
        require_admin(actor)
        month = self.current_month()
        with acting_as(actor), self._factory.begin() as session:
            self._check_category(session, category_id, "expense", first=False)
            self._put(
                session,
                category_id,
                "expense",
                LIMIT,
                _cents(amount or ZERO),
                m.BudgetOrigin.EDITED,
                month,
            )
        log_event(_log, logging.INFO, "budget.limit", category_id=category_id)

    def answer_special(self, actor: Actor, question_id: int, accept: bool) -> None:
        """Answer one «possible»: it comes back every year or it does not."""
        require_admin(actor)
        month = self.current_month()
        found = self._estimates.estimate(actor)
        wanted = next((p for p in found.possible if self._question_id(p) == question_id), None)
        if wanted is None or (wanted.group_key is None and wanted.category_id is None):
            raise BudgetError("E_BUDGET_SPECIAL_NOT_FOUND")
        category_id = None if wanted.group_key is not None else wanted.category_id
        state = m.BudgetSpecialState.ACCEPTED if accept else m.BudgetSpecialState.DECLINED
        with acting_as(actor), self._factory.begin() as session:
            row = session.scalar(
                select(m.BudgetSpecial).where(
                    m.BudgetSpecial.category_id.is_(category_id)
                    if category_id is None
                    else m.BudgetSpecial.category_id == category_id,
                    m.BudgetSpecial.group_key.is_(None)
                    if wanted.group_key is None
                    else m.BudgetSpecial.group_key == wanted.group_key,
                    m.BudgetSpecial.direction == m.PlannedDirection(wanted.direction),
                    m.BudgetSpecial.month_of_year == wanted.month_of_year,
                    m.BudgetSpecial.valid_from == month,
                )
            )
            if row is None:
                row = m.BudgetSpecial(
                    category_id=category_id,
                    group_key=wanted.group_key,
                    direction=m.PlannedDirection(wanted.direction),
                    month_of_year=wanted.month_of_year,
                    valid_from=month,
                )
                session.add(row)
            row.amount = _cents(wanted.amount)
            row.state = state
        log_event(_log, logging.INFO, "budget.special", accepted=accept)

    def undo_special(self, actor: Actor, question_id: int) -> None:
        """Take back what was answered to a «possible»: it is a question again. The plan of the
        finished months is already saved."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            rows = [
                x
                for x in session.scalars(select(m.BudgetSpecial))
                if self._question_id(x) == question_id
            ]
            if not rows:
                raise BudgetError("E_BUDGET_SPECIAL_NOT_FOUND")
            for row in rows:
                session.delete(row)
        log_event(_log, logging.INFO, "budget.special_undo", n=len(rows))

    def mark_up_to_date(self, actor: Actor, account_id: int) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            account = session.get(m.Account, account_id)
            if account is None or account.archived_at is not None:
                raise BudgetError("E_NOT_FOUND")
            row = session.get(m.AccountUpToDate, account_id)
            if row is None:
                session.add(m.AccountUpToDate(account_id=account_id, on_date=self._today()))
            else:
                row.on_date = self._today()
        log_event(_log, logging.INFO, "budget.up_to_date", account_id=account_id)

    def set_movement_month(self, actor: Actor, movement_id: int, month: date | None) -> None:
        """The month a movement counts in for the budget, whatever its date; None: its own."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            movement = session.get(m.Movement, movement_id)
            if movement is None:
                raise BudgetError("E_NOT_FOUND")
            movement.budget_month = None if month is None else month_start(month)
        log_event(_log, logging.INFO, "budget.movement_month", movement_id=movement_id)

    def save_finished_months(self, actor: Actor = SYSTEM_ACTOR) -> int:
        """Keep the plan of each finished month since the budget was first accepted, once. For the
        daily job; how many were kept."""
        require_admin(actor)
        current = self.current_month()
        with self._factory() as session:
            first = self._first_accepted(session)
            if first is None:
                return 0
            done = set(session.scalars(select(m.BudgetMonth.month)))
        pending = []
        month = max(first, add_months(current, -MONTHS_BACK))
        while month < current:
            if month not in done:
                pending.append(month)
            month = add_months(month, 1)
        for month in pending:
            self._save_month(actor, month)
        if pending:
            log_event(_log, logging.INFO, "budget.months_saved", n=len(pending))
        return len(pending)

    # ------------------------------------------------------------------ helpers

    def _save_month(self, actor: Actor, month: date) -> None:
        end = month_end(month)
        # the estimate as that month saw it, as `pace` computes it for a past month
        then = BudgetEstimates(
            self._factory, secret=self._secret, today=lambda: end, text_key_of=self._text_key_of
        )
        found = then.outlook(actor, months=1).estimate
        rows: list[m.BudgetMonthLine] = []

        def row(
            kind: m.BudgetMonthLineKind,
            category_id: int | None,
            direction: str,
            receipts: Decimal,
            usual: Decimal,
            special: Decimal,
            budget: Decimal | None = None,
        ) -> None:
            with calc_context():
                total = receipts + usual + special if budget is None else budget
            rows.append(
                m.BudgetMonthLine(
                    month=month,
                    kind=kind,
                    category_id=category_id,
                    direction=m.PlannedDirection(direction),
                    receipts=receipts,
                    usual=usual,
                    special=special,
                    total=total,
                )
            )

        for x in _month_lines(found, month):
            row(
                m.BudgetMonthLineKind.CATEGORY,
                x.category_id,
                x.direction,
                _cents(x.receipts),
                _cents(x.usual),
                _cents(x.special),
                _cents(x.budget),  # what was wanted, also below what had a date
            )
        row(
            m.BudgetMonthLineKind.CONTINGENCY,
            None,
            "expense",
            ZERO,
            _cents(found.contingency_by_month[0]),
            ZERO,
        )
        principal = _cents(found.principal(month))
        if principal:
            row(m.BudgetMonthLineKind.LOAN_PRINCIPAL, None, "expense", principal, ZERO, ZERO)
        with acting_as(actor), self._factory.begin() as session:
            if session.get(m.BudgetMonth, month) is not None:
                return
            session.add(m.BudgetMonth(month=month, provisional=found.provisional))
            session.flush()
            session.add_all(rows)

    def _checked(self, month: date, current: date) -> date:
        month = month_start(month)
        if not add_months(current, -MONTHS_BACK) <= month <= add_months(current, MONTHS_AHEAD):
            raise BudgetError("E_MONTH_RANGE")
        return month

    @staticmethod
    def _parents(session: Session) -> dict[int, int | None]:
        return {
            ident: parent
            for ident, parent in session.execute(select(m.Category.id, m.Category.parent_id))
        }

    @staticmethod
    def _unconverted(session: Session) -> bool:
        """Whether the amounts of 1.1.0 are still to be converted, because it failed at the start
        (`app.budget.upgrade`): a bill may be counted twice until then."""
        return budget_version(session) < 1 and (
            session.scalar(
                select(m.BudgetLine.id).where(m.BudgetLine.kind == m.BudgetLineKind.USUAL).limit(1)
            )
            is not None
        )

    @staticmethod
    def _first_accepted(session: Session) -> date | None:
        return session.scalar(
            select(func.min(m.BudgetLine.valid_from)).where(m.BudgetLine.kind != LIMIT)
        )

    @staticmethod
    def _limits(session: Session, month: date) -> dict[int, Decimal]:
        out: dict[int, Decimal] = {}
        for x in session.scalars(
            select(m.BudgetLine)
            .where(m.BudgetLine.kind == LIMIT, m.BudgetLine.valid_from <= month)
            .order_by(m.BudgetLine.valid_from, m.BudgetLine.id)
        ):
            if x.category_id is not None:
                out[x.category_id] = x.amount
        return {k: v for k, v in out.items() if v > 0}

    @staticmethod
    def _saved(session: Session, month: date) -> dict[tuple[Any, str], Decimal] | None:
        if session.get(m.BudgetMonth, month) is None:
            return None
        out: dict[tuple[Any, str], Decimal] = {}
        for x in session.scalars(select(m.BudgetMonthLine).where(m.BudgetMonthLine.month == month)):
            key: Any = x.category_id
            if x.kind is m.BudgetMonthLineKind.CONTINGENCY:
                key = "contingency"
            elif x.kind is m.BudgetMonthLineKind.LOAN_PRINCIPAL:
                key = "principal"
            out[(key, x.direction.value)] = x.total
        return out

    @staticmethod
    def _plan_of(
        pace: MonthPace, saved: Mapping[tuple[Any, str], Decimal] | None
    ) -> dict[tuple[Any, str], Decimal]:
        """The budget of each line, to the cent: the kept one, or else that of the pace."""
        if saved is not None:
            return dict(saved)
        out: dict[tuple[Any, str], Decimal] = {
            (x.category_id, x.direction): _cents(x.budget) for x in pace.lines
        }
        out[("contingency", "expense")] = _cents(pace.contingency.budget)
        return out

    @classmethod
    def _line(
        cls,
        key: Key,
        line: PaceLine | None,
        budget: Decimal,
        past: bool,
        *,
        warn: bool = True,
    ) -> dict[str, Any]:
        spent = ZERO if line is None else _cents(line.spent)
        normal = ZERO if line is None else _cents(line.normal)
        closing = ZERO if line is None else _cents(line.closing)
        return {
            "category_id": key[0],
            "direction": key[1],
            **cls._state(spent, budget, closing, normal, past, warn=warn),
            "shown": any((spent, budget, closing)),
        }

    @staticmethod
    def _state(
        spent: Decimal,
        budget: Decimal,
        closing: Decimal,
        normal: Decimal,
        past: bool,
        *,
        warn: bool = True,
    ) -> dict[str, Any]:
        """`over`: more than the amount is spent; `fast`: it would be; `free`: without an amount
        the spending is only followed."""
        if past:  # nothing more is to come
            normal, closing = budget, spent
        with calc_context():
            if budget == 0:
                state, gap = "free", spent
            elif spent > budget:
                state, gap = "over", spent - budget
            elif warn and not past and _over(closing, budget):
                state, gap = "fast", closing - budget
            else:
                state, gap = "ok", budget - spent
        return {
            "spent": _text(spent),
            "budget": _text(budget),
            "normal": _text(normal),
            "closing": _text(closing),
            "state": state,
            "gap": _text(gap),
        }

    @staticmethod
    def _one_off_names(session: Session) -> dict[int, str]:
        return {
            ident: name
            for ident, name in session.execute(select(m.BudgetOneOff.id, m.BudgetOneOff.name))
        }

    @staticmethod
    def _unclassified(session: Session, pace: MonthPace) -> dict[str, Any] | None:
        """The expenses of the month without a category."""
        found = [
            x.value
            for x in pace.movements
            if x.category_id is None and x.direction == "expense" and not x.extraordinary
        ]
        if not found:
            return None
        return {"n": len(found), "amount": _text(sum(found, ZERO))}

    def _check_category(
        self, session: Session, category_id: int | None, direction: str, *, first: bool
    ) -> None:
        if category_id is None and first:
            return  # what is not classified
        category = None if category_id is None else session.get(m.Category, category_id)
        if (
            category is None
            or category.kind.value != direction
            or (category.parent_id is None) is not first
        ):
            raise BudgetError("E_BUDGET_CATEGORY")

    def _put_from(
        self,
        session: Session,
        found: Estimate,
        parents: Mapping[int, int | None],
        key: Key,
        amount: Decimal,
    ) -> None:
        """The amount of a normal month from the current one on. When something that comes every
        month begins or ends later, a planned item or a loan, the amount changes then by the same
        as what is usual."""
        month = found.months[0]
        for kind in (TOTAL, m.BudgetLineKind.USUAL):
            self._delete(session, key, kind, since=month)
        # with a conversion half done each month still has its own, which nobody gave (`upgrade`)
        halfway = budget_version(session) == 1
        self._delete(session, key, MONTH, since=month, until=None if halfway else month)
        steps = [
            (x.month, _cents(x.usual_proposed), _cents(x.normal_proposed))
            for x in found.lines
            if (x.category_id, x.direction) == key
        ]
        proposed = steps[0][2] if steps else ZERO
        self._put(session, key[0], key[1], TOTAL, amount, _origin(amount, proposed), month)
        each = _every_month(found, parents, key)
        for (before, usual, _), (since, usual_then, normal_then) in pairwise(steps):
            if each.get(before) == each.get(since) and usual == usual_then:
                continue
            with calc_context():
                then = max(ZERO, amount + normal_then - proposed)
            self._put(session, key[0], key[1], TOTAL, then, _origin(then, normal_then), since)

    @staticmethod
    def _delete(
        session: Session,
        key: Key,
        kind: m.BudgetLineKind,
        *,
        since: date,
        until: date | None = None,
    ) -> None:
        category_id, direction = key
        rows = session.scalars(
            select(m.BudgetLine).where(
                m.BudgetLine.category_id.is_(None)
                if category_id is None
                else m.BudgetLine.category_id == category_id,
                m.BudgetLine.direction == m.PlannedDirection(direction),
                m.BudgetLine.kind == kind,
                m.BudgetLine.valid_from >= since,
                m.BudgetLine.valid_from <= (until or date.max),
            )
        )
        for row in rows.all():
            session.delete(row)  # one by one: each goes to the audit log
        session.flush()

    @staticmethod
    def _put(
        session: Session,
        category_id: int | None,
        direction: str,
        kind: m.BudgetLineKind,
        amount: Decimal,
        origin: m.BudgetOrigin,
        month: date,
    ) -> None:
        """One row per month it starts: a change in another month leaves the past as it was."""
        row = session.scalar(
            select(m.BudgetLine).where(
                m.BudgetLine.category_id.is_(None)
                if category_id is None
                else m.BudgetLine.category_id == category_id,
                m.BudgetLine.direction == m.PlannedDirection(direction),
                m.BudgetLine.kind == kind,
                m.BudgetLine.valid_from == month,
            )
        )
        if row is None:
            row = m.BudgetLine(
                category_id=category_id,
                direction=m.PlannedDirection(direction),
                kind=kind,
                valid_from=month,
            )
            session.add(row)
        row.amount = amount
        row.origin = origin
        session.flush()

    def _question_id(self, possible: Any) -> int:
        """A stable number for a question that is not stored: never a text in an address."""
        text = (
            f"special {None if possible.group_key else possible.category_id} "
            f"{possible.group_key} {possible.direction} {possible.month_of_year}"
        )
        return int.from_bytes(hmac.new(self._secret, text.encode(), hashlib.sha256).digest()[:6])

    def _questions(
        self, found: Estimate, series: Sequence[RecurringSeries]
    ) -> list[dict[str, Any]]:
        asked = [p for p in found.possible if p.group_key is not None or p.category_id is not None]
        if not asked:
            return []
        by_key = {(s.direction, s.key[1]): s for s in series}
        names = self._movement_names(
            by_key[key].charges[-1].movement_id
            for p in asked
            if (key := (p.direction, p.group_key or "")) in by_key
        )
        out = []
        for p in asked:
            payer = by_key.get((p.direction, p.group_key or ""))
            if p.group_key is None:
                what = "category"
            else:
                what = "payer" if p.direction == "income" else "charge"
            out.append(
                {
                    "id": self._question_id(p),
                    "what": what,
                    "category_id": p.category_id,
                    "name": None if payer is None else names.get(payer.charges[-1].movement_id),
                    "direction": p.direction,
                    "month_of_year": p.month_of_year,
                    "amount": _text(p.amount),
                }
            )
        return out

    def _answers(self, series: Sequence[RecurringSeries]) -> list[dict[str, Any]]:
        """What the user answered about each month of the year, the last answer of each."""
        with self._factory() as session:
            latest = {
                (x.category_id, x.group_key, x.direction, x.month_of_year): x
                for x in session.scalars(
                    select(m.BudgetSpecial)
                    .where(m.BudgetSpecial.state != m.BudgetSpecialState.POSSIBLE)
                    .order_by(m.BudgetSpecial.valid_from, m.BudgetSpecial.id)
                )
            }
        by_key = {(s.direction, s.key[1]): s.charges[-1].movement_id for s in series}
        payers = {
            x.id: by_key.get((x.direction.value, x.group_key))
            for x in latest.values()
            if x.group_key is not None
        }
        names = self._movement_names(i for i in payers.values() if i is not None)
        return [
            {
                "id": self._question_id(x),
                "category_id": x.category_id,
                "name": names.get(payers.get(x.id) or 0),
                "direction": x.direction.value,
                "month_of_year": x.month_of_year,
                "amount": _text(x.amount),
                "accepted": x.state is m.BudgetSpecialState.ACCEPTED,
            }
            for x in sorted(latest.values(), key=lambda x: (x.month_of_year, x.id))
        ]

    def _movement_names(self, ids: Iterable[int]) -> dict[int, str]:
        wanted = sorted(set(ids))
        if not wanted:
            return {}
        with self._factory() as session:
            return {
                ident: party or description or ""
                for ident, party, description in session.execute(
                    select(m.Movement.id, m.Movement.counterparty, m.Movement.description).where(
                        m.Movement.id.in_(wanted)
                    )
                )
            }

    def _receipt_views(
        self, receipts: Sequence[Receipt], series: Sequence[RecurringSeries]
    ) -> list[dict[str, Any]]:
        if not receipts:
            return []
        by_ref = {(s.direction, f"{s.key[0]}:{s.key[1]}:{s.currency}"): s for s in series}
        by_key = {(s.direction, s.key[1]): s for s in series}
        found: list[RecurringSeries | None] = [
            by_key.get((r.direction, r.ref.removeprefix("special:")))
            if r.ref.startswith("special:")
            else by_ref.get((r.direction, r.ref))
            if r.source == "series"
            else None
            for r in receipts
        ]
        names = self._movement_names(s.charges[-1].movement_id for s in found if s is not None)
        items = [int(r.ref) for r in receipts if r.source == "planned"]
        loans = [int(r.ref.split(":")[0]) for r in receipts if r.source == "loan"]
        with self._factory() as session:
            item_names = dict(
                session.execute(
                    select(m.PlannedItem.id, m.PlannedItem.name).where(m.PlannedItem.id.in_(items))
                ).all()
            )
            loan_names = dict(
                session.execute(select(m.Loan.id, m.Loan.name).where(m.Loan.id.in_(loans))).all()
            )
        out = []
        for r, s in zip(receipts, found, strict=True):
            if r.source == "planned":
                name = item_names.get(int(r.ref), "")
            elif r.source == "loan":
                name = loan_names.get(int(r.ref.split(":")[0]), "")
            else:
                name = "" if s is None else names.get(s.charges[-1].movement_id, "")
            view: dict[str, Any] = {
                "name": name,
                "due": r.due,
                "amount": _text(r.amount),
                "principal": _text(r.principal) if r.principal else None,
                "source": r.source,
                "direction": r.direction,
                "monthly": None,
            }
            if s is not None and s.periodicity == "yearly" and r.source == "series":
                with calc_context():
                    view["monthly"] = _text(r.amount / 12)
            out.append(view)
        return out

    @staticmethod
    def _accounts(session: Session, today: date) -> list[dict[str, Any]]:
        """Up to when each account that counts has its data."""
        day = balance_date()
        until: dict[int, date] = dict(
            session.execute(
                select(m.Movement.account_id, func.max(day))
                .where(day <= today)
                .group_by(m.Movement.account_id)
            ).all()
        )
        for row in session.scalars(select(m.AccountUpToDate)):
            if row.account_id in until:
                until[row.account_id] = max(until[row.account_id], min(row.on_date, today))
        out = []
        for account in session.scalars(
            select(m.Account)
            .where(m.Account.archived_at.is_(None), m.Account.track_cashflow.is_(True))
            .order_by(m.Account.name, m.Account.id)
        ):
            if account.id in until:
                last = until[account.id]
                if isinstance(last, str):  # max() of the date expression
                    last = date.fromisoformat(last)
                out.append(
                    {
                        "id": account.id,
                        "name": account.name,
                        "until": last,
                        "behind": last < today,
                    }
                )
        return out

    def _movement_views(self, session: Session, ids: Sequence[int]) -> list[dict[str, Any]]:
        if not ids:
            return []
        rows = session.execute(
            select(m.Movement, m.Account.name)
            .join(m.Account, m.Account.id == m.Movement.account_id)
            .where(m.Movement.id.in_(ids))
            .order_by(m.Movement.trade_date, m.Movement.id)
        )
        return [
            {
                "id": x.id,
                "date": x.value_date or x.trade_date,
                "account": account,
                "description": x.description,
                "counterparty": x.counterparty,
                "amount": _text(x.amount),
                "currency": x.currency,
                "category_id": x.category_id,
            }
            for x, account in rows
        ]

    @staticmethod
    def _chart(
        month: date, today: date, line: PaceLine | None, budget: Decimal, movements: Sequence[Any]
    ) -> dict[str, Any]:
        """Day by day: spent so far, what is usual and the budget."""
        days = month_end(month).day
        per_day = [ZERO] * days
        with calc_context():
            for x in movements:
                # counted in this month, paid in another: at the nearest end
                day = x.on.day if month_start(x.on) == month else 1 if x.on < month else days
                per_day[day - 1] += x.value
            spent: list[str | None] = []
            total = ZERO
            seen = (min(today, month_end(month)) - month + timedelta(days=1)).days
            for day, value in enumerate(per_day, start=1):
                total += value
                spent.append(_text(total) if day <= seen else None)
        normal = [ZERO] * days if line is None else list(line.normal_by_day)
        return {
            "labels": [str(d) for d in range(1, days + 1)],
            "spent": spent,
            "normal": [_text(x) for x in normal],
            "budget": _text(budget),
        }


def _top(parents: Mapping[int, int | None], category_id: int | None) -> int | None:
    if category_id is None:
        return None
    return parents.get(category_id) or category_id


def _month_lines(found: Estimate, month: date) -> list[EstimateLine]:
    return [x for x in found.lines if x.month == month]


def _over(closing: Decimal, budget: Decimal) -> bool:
    """Worth a warning: more than `WARNING_OVER` above the budget. Without a budget the spending
    is only followed."""
    with calc_context():
        return budget > 0 and closing > budget * (1 + WARNING_OVER)


def _is_fixed(line: EstimateLine) -> bool:
    """Most of what is usual comes in bills with their date: there is little to decide each day."""
    with calc_context():
        return line.monthly > 0 and line.monthly >= FIXED_SHARE * line.normal_proposed


def _every_month(
    found: Estimate, parents: Mapping[int, int | None], key: Key
) -> dict[date, frozenset[tuple[str, str]]]:
    """What comes in each month of all that comes every month: a series, an item or a loan."""
    out: dict[date, set[tuple[str, str]]] = {x: set() for x in found.months}
    for r in found.receipts:
        if r.monthly and (_top(parents, r.category_id), r.direction) == key:
            ref = r.ref.split(":")[0] if r.source == "loan" else r.ref
            out[month_start(r.due)].add((r.source, ref))
    return {k: frozenset(v) for k, v in out.items()}


def _origin(amount: Decimal, proposed: Decimal) -> m.BudgetOrigin:
    return m.BudgetOrigin.PROPOSED if amount == proposed else m.BudgetOrigin.EDITED


def _slider_max(amount: Decimal) -> str:
    """Twice the amount, to the next 50."""
    with calc_context():
        steps = max(ONE, (amount * 2 / SLIDER_STEP).to_integral_value(ROUND_CEILING))
        return str(int(steps * SLIDER_STEP))


def _name(value: str) -> str:
    text = " ".join(value.split())
    if not 1 <= len(text) <= MAX_NAME:
        raise BudgetError("E_BUDGET_ONE_OFF_NAME")
    return text


__all__ = ["BudgetError", "BudgetService", "LineInput"]
