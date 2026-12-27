"""The budget of the month (SPEC 16.3.5): what the user accepts, the answers to the questions,
the limits, the month a movement counts in and the plan kept of a finished month. The figures come
from `BudgetEstimates`; only what is accepted or answered is written.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from itertools import pairwise
from typing import Any, Final, cast

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.budget.estimates import BudgetEstimates
from app.cashflow.categories import Categories
from app.cashflow.errors import CashflowDomainError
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
CENT: Final = Decimal("0.01")
# a new amount is proposed when the usual one is this far from the accepted one (SPEC 16.3.5)
CHANGE_SHARE: Final = Decimal("0.15")
CHANGE_AMOUNT: Final = Decimal(20)
MONTHS_BACK: Final = 24
MONTHS_AHEAD: Final = 11
USUAL: Final = m.BudgetLineKind.USUAL
CONTINGENCY: Final = m.BudgetLineKind.CONTINGENCY
LIMIT: Final = m.BudgetLineKind.LIMIT

# category (first level; None: unclassified) and side
Key = tuple[int | None, Direction]


class BudgetError(CashflowDomainError):
    """A refused budget request; `code` is a closed ``E_*`` code."""


@dataclass(frozen=True)
class LineInput:
    category_id: int | None
    direction: Direction
    kind: str  # "usual" or "contingency"
    amount: Decimal


def _cents(value: Decimal) -> Decimal:
    with calc_context():
        return value.quantize(CENT)  # ROUND_HALF_EVEN, the context of the calculations


def _text(value: Decimal) -> str:
    return money(value) or "0.00"


def _order(key: Key) -> tuple[bool, bool, int]:
    return key[1] != "income", key[0] is None, key[0] or 0


class BudgetService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        secret: bytes,
        estimates: BudgetEstimates,
        categories: Categories,
        today: Callable[[], date],
    ) -> None:
        self._factory = factory
        self._secret = secret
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

    def review(self, actor: Actor) -> dict[str, Any]:
        """The proposal of the current month, line by line, with why."""
        require_viewer(actor)
        today = self._today()
        month = month_start(today)
        found = self._estimates.estimate(actor)
        with self._factory() as session:
            parents = self._parents(session)
            currency = base_currency(session)
        series = self._estimates.series(actor)
        receipts = [r for r in found.receipts if month_start(r.due) == month]
        views = self._receipt_views(receipts, series)
        by_key: dict[Key, list[dict[str, Any]]] = {}
        for r, view in zip(receipts, views, strict=True):
            by_key.setdefault((_top(parents, r.category_id), r.direction), []).append(view)
        out: dict[str, list[dict[str, Any]]] = {"income": [], "expense": []}
        totals = {"income": ZERO, "expense": ZERO}
        for line in _month_lines(found, month):
            usual = _cents(line.usual_proposed)
            parts = (_cents(line.receipts), _cents(line.special), usual)
            if not any(parts):
                continue
            total = sum(parts, ZERO)
            totals[line.direction] += total
            out[line.direction].append(
                {
                    "category_id": line.category_id,
                    "direction": line.direction,
                    "receipts": _text(parts[0]),
                    "special": _text(parts[1]),
                    "usual": _text(usual),
                    "total": _text(total),
                    "items": by_key.get((line.category_id, line.direction), []),
                }
            )
        contingency = _cents(found.contingency)
        totals["expense"] += contingency
        principal = sum((_cents(r.principal) for r in receipts), ZERO)
        return {
            "currency": currency,
            "month": month_text(month),
            "token": self._token(found, month),
            "history_months": found.history_months,
            "too_short": found.history_months < MIN_MONTHS,
            "provisional": found.provisional,
            "unloaded_months": found.unloaded_months,
            "truncated": found.truncated,
            "income": out["income"],
            "expense": out["expense"],
            "contingency": _text(contingency),
            "totals": {k: _text(v) for k, v in totals.items()},
            "principal": _text(principal) if principal else None,
            "possible": self._questions(found, series),
            "answered": self._answers(series),
        }

    def month(self, actor: Actor, month: date) -> dict[str, Any]:
        require_viewer(actor)
        today = self._today()
        current = month_start(today)
        month = self._checked(month, current)
        pace = self._estimates.pace(actor, month)
        found = self._estimates.estimate(actor)
        series = self._estimates.series(actor)
        with self._factory() as session:
            parents = self._parents(session)
            currency = base_currency(session)
            limits = self._limits(session, month)
            saved = self._saved(session, month) if month < current else None
            accounts = self._accounts(session, today)
            first_accepted = self._first_accepted(session)
            accepted = self._accepted(session, month)
            budget = self._plan_of(pace, saved)
            apart = [x for x in pace.movements if x.extraordinary]
            movements = self._movement_views(session, [x.movement_id for x in apart])
        past = month < current
        children = self._children_spent(pace, parents, limits)
        sides: dict[str, dict[str, Any]] = {}
        pace_lines = {(x.category_id, x.direction): x for x in pace.lines}
        for direction in ("income", "expense"):
            # the kept plan also has its contingency and principal, under a name
            keys = sorted(
                (
                    cast(Key, k)
                    for k in {*pace_lines, *budget}
                    if k[1] == direction and not isinstance(k[0], str)
                ),
                key=_order,
            )
            lines = [
                self._line(key, pace_lines.get(key), budget.get(key, ZERO), past) for key in keys
            ]
            for line in lines:
                line["children"] = children.get((line["category_id"], direction), [])
                line["over_limit"] = any(c["over"] for c in line["children"])
            lines = [x for x in lines if x.pop("shown")]
            sides[direction] = {"lines": lines}
        planned_contingency = budget.get(("contingency", "expense"), ZERO)
        contingency = self._line(
            (None, "expense"), pace.contingency, planned_contingency, past, warn=False
        )
        contingency.pop("shown")
        for direction, data in sides.items():
            rows = [*data["lines"], *([contingency] if direction == "expense" else [])]
            # the sum of what is shown, to the cent
            totals = {
                k: sum((Decimal(x[k]) for x in rows), ZERO)
                for k in ("spent", "budget", "normal", "closing")
            }
            data["total"] = {k: _text(v) for k, v in totals.items()}
            data["total"]["over"] = direction == "expense" and _over(
                totals["closing"], totals["budget"]
            )
            data["total"]["bar"] = _bar(totals["spent"], totals["normal"], totals["budget"])
        principal = pace.principal
        repaid_budget = budget.get(("principal", "expense"), principal.budget)
        changes = self._changes(found, accepted) if month == current else []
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
            "accepted": first_accepted is not None,
            "too_short": found.history_months < MIN_MONTHS,
            "history_months": found.history_months,
            "provisional": pace.provisional,
            "unloaded_months": found.unloaded_months,
            "truncated": pace.truncated,
            "income": sides["income"],
            "expense": sides["expense"],
            "contingency": contingency,
            "apart": movements,
            "principal": {
                "spent": _text(principal.spent),
                "budget": _text(repaid_budget),
                "closing": _text(principal.closing),
            }
            if repaid_budget or principal.spent
            else None,
            "loans_unlinked": len(pace.assumed_loans),
            "pending": [] if past else self._receipt_views(pace.pending, series),
            "missing": self._receipt_views(pace.missing, series),
            "accounts": accounts if month == current else [],
            "changes": changes,
            "possible": self._questions(found, series) if month == current else [],
            "answered": self._answers(series) if month == current else [],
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
        series = self._estimates.series(actor)
        usual = None
        if month == current:
            wanted = (category_id, direction)
            usual = next(
                (
                    _text(x.usual)
                    for x in _month_lines(self._estimates.estimate(actor), month)
                    if (x.category_id, x.direction) == wanted
                ),
                "0.00",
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
            found = by_id[view["id"]]
            view["value"] = _text(found.value)
            view["receipt"] = found.receipt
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
        receipts = [
            r
            for r in pace.pending
            if (_top(parents, r.category_id), r.direction) == key and not past
        ]
        return {
            "currency": currency,
            "month": month_text(month),
            "category_id": category_id,
            "direction": direction,
            "past": past,
            "line": shown,
            "usual": usual,  # besides the bills; only the current month can be changed
            "subcategories": rows,
            "direct": _text(spent.get(category_id, ZERO)),
            "movements": movements,
            "pending": self._receipt_views(receipts, series),
            "chart": self._chart(month, today, line, budget, mine),
        }

    def home(self, actor: Actor) -> dict[str, Any] | None:
        """For the Summary: how the month will end and the category that strays most. None until
        the user has accepted a budget."""
        require_viewer(actor)
        with self._factory() as session:
            if self._first_accepted(session) is None:
                return None
        month = self.current_month()
        pace = self._estimates.pace(actor, month)
        budget = pace.expense.budget
        closing = pace.expense.closing
        with calc_context():
            over = [
                x
                for x in pace.lines
                if x.direction == "expense" and _over(_cents(x.closing), _cents(x.budget))
            ]
            worst = max(
                over, key=lambda x: (x.closing - x.budget, -(x.category_id or 0)), default=None
            )
        out: dict[str, Any] = {
            "month": month_text(month),
            "closing": _text(closing),
            "budget": _text(budget),
            "over": _over(closing, budget),
            "worst": None,
        }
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

    def accept(self, actor: Actor, token: str, lines: Sequence[LineInput]) -> int:
        """«Accept all»: the whole proposal from the current month on, with what the user
        changed. Refused if the proposal is not the one the user saw."""
        require_admin(actor)
        month = self.current_month()
        found = self._estimates.estimate(actor)
        if not hmac.compare_digest(token, self._token(found, month)):
            raise BudgetError("E_BUDGET_STALE")
        proposed: dict[tuple[int | None, Direction, str], Decimal] = {
            (x.category_id, x.direction, "usual"): _cents(x.usual_proposed)
            for x in _month_lines(found, month)
        }
        proposed[(None, "expense", "contingency")] = _cents(found.contingency)
        amounts = dict(proposed)
        for line in lines:
            key = (line.category_id, line.direction, line.kind)
            if key not in proposed:
                raise BudgetError("E_BUDGET_CATEGORY")
            amounts[key] = _cents(line.amount)
        with acting_as(actor), self._factory.begin() as session:
            for (category_id, direction, kind), amount in amounts.items():
                origin = (
                    m.BudgetOrigin.PROPOSED
                    if amount == proposed[(category_id, direction, kind)]
                    else m.BudgetOrigin.EDITED
                )
                self._put_from(
                    session, found, category_id, direction, m.BudgetLineKind(kind), amount, origin
                )
        log_event(_log, logging.INFO, "budget.accept", n=len(amounts))
        return len(amounts)

    def set_lines(self, actor: Actor, lines: Sequence[LineInput]) -> int:
        """Change amounts from the current month on."""
        require_admin(actor)
        month = self.current_month()
        found = self._estimates.estimate(actor)
        proposed = {
            (x.category_id, x.direction): _cents(x.usual_proposed)
            for x in _month_lines(found, month)
        }
        with acting_as(actor), self._factory.begin() as session:
            for line in lines:
                kind = m.BudgetLineKind(line.kind)
                if kind is CONTINGENCY:
                    if line.category_id is not None or line.direction != "expense":
                        raise BudgetError("E_BUDGET_CATEGORY")
                    was = _cents(found.contingency)
                else:
                    self._check_category(session, line.category_id, line.direction, first=True)
                    was = proposed.get((line.category_id, line.direction), ZERO)
                amount = _cents(line.amount)
                origin = m.BudgetOrigin.PROPOSED if amount == was else m.BudgetOrigin.EDITED
                self._put_from(
                    session, found, line.category_id, line.direction, kind, amount, origin
                )
        log_event(_log, logging.INFO, "budget.lines", n=len(lines))
        return len(lines)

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
        then = BudgetEstimates(self._factory, secret=self._secret, today=lambda: end)
        found = then.outlook(actor, months=1).estimate
        rows: list[m.BudgetMonthLine] = []

        def row(
            kind: m.BudgetMonthLineKind,
            category_id: int | None,
            direction: str,
            receipts: Decimal,
            usual: Decimal,
            special: Decimal,
        ) -> None:
            with calc_context():
                total = receipts + usual + special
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
    def _first_accepted(session: Session) -> date | None:
        return session.scalar(
            select(func.min(m.BudgetLine.valid_from)).where(m.BudgetLine.kind != LIMIT)
        )

    @staticmethod
    def _accepted(session: Session, month: date) -> dict[tuple[int | None, str, str], Decimal]:
        """The accepted amounts in force in `month`."""
        out: dict[tuple[int | None, str, str], Decimal] = {}
        for x in session.scalars(
            select(m.BudgetLine)
            .where(m.BudgetLine.kind != LIMIT, m.BudgetLine.valid_from <= month)
            .order_by(m.BudgetLine.valid_from, m.BudgetLine.id)
        ):
            out[(x.category_id, x.direction.value, x.kind.value)] = x.amount
        return out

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

    @staticmethod
    def _line(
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
        if past:  # nothing more is to come
            normal, closing = budget, spent
        return {
            "category_id": key[0],
            "direction": key[1],
            "spent": _text(spent),
            "budget": _text(budget),
            "normal": _text(normal),
            "closing": _text(closing),
            "over": warn and key[1] == "expense" and _over(closing, budget),
            "bar": _bar(spent, normal, budget),
            "shown": any((spent, budget, closing)),
        }

    @staticmethod
    def _children_spent(
        pace: MonthPace, parents: Mapping[int, int | None], limits: Mapping[int, Decimal]
    ) -> dict[Key, list[dict[str, Any]]]:
        spent: dict[int, Decimal] = {}
        with calc_context():
            for x in pace.movements:
                if (
                    x.category_id is not None
                    and parents.get(x.category_id) is not None
                    and not x.extraordinary
                    and x.direction == "expense"
                ):
                    spent[x.category_id] = spent.get(x.category_id, ZERO) + x.value
        out: dict[Key, list[dict[str, Any]]] = {}
        for ident in sorted({*spent, *(i for i in limits if parents.get(i) is not None)}):
            used = _cents(spent.get(ident, ZERO))
            limit = limits.get(ident)
            out.setdefault((parents[ident], "expense"), []).append(
                {
                    "category_id": ident,
                    "spent": _text(used),
                    "limit": None if limit is None else _text(limit),
                    "over": limit is not None and used > limit,
                }
            )
        return out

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
        category_id: int | None,
        direction: Direction,
        kind: m.BudgetLineKind,
        amount: Decimal,
        origin: m.BudgetOrigin,
    ) -> None:
        """An amount from the current month on. A planned item that begins or ends later changes
        the usual spending from then on, by the same as in the proposal: without this, what the
        item already counts would be in both."""
        month = found.months[0]
        later = session.scalars(
            select(m.BudgetLine).where(
                m.BudgetLine.category_id.is_(None)
                if category_id is None
                else m.BudgetLine.category_id == category_id,
                m.BudgetLine.direction == m.PlannedDirection(direction),
                m.BudgetLine.kind == kind,
                m.BudgetLine.valid_from > month,
            )
        )
        for row in later.all():
            session.delete(row)  # one by one: each goes to the audit log
        session.flush()
        self._put(session, category_id, direction, kind, amount, origin, month)
        if kind is not m.BudgetLineKind.USUAL:
            return
        steps = [
            (x.month, _cents(x.usual_proposed))
            for x in found.lines
            if (x.category_id, x.direction) == (category_id, direction)
        ]
        first = steps[0][1] if steps else ZERO
        for (_, was), (since, now) in pairwise(steps):
            if now != was:
                with calc_context():
                    then = max(ZERO, amount + now - first)
                self._put(session, category_id, direction, kind, then, origin, since)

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

    def _token(self, found: Estimate, month: date) -> str:
        """Changes when what the review shows changes."""
        parts = [month_text(month), str(_cents(found.contingency))]
        for x in _month_lines(found, month):
            parts.append(
                f"{x.category_id} {x.direction} {_cents(x.receipts)} {_cents(x.special)}"
                f" {_cents(x.usual_proposed)}"
            )
        return hmac.new(self._secret, "\n".join(parts).encode(), hashlib.sha256).hexdigest()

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

    def _changes(
        self, found: Estimate, accepted: Mapping[tuple[int | None, str, str], Decimal]
    ) -> list[dict[str, Any]]:
        """The amounts to propose again, after something was accepted."""
        if not accepted:
            return []
        month = self.current_month()
        rows: list[tuple[int | None, Direction, str, Decimal | None, Decimal]] = [
            (
                x.category_id,
                x.direction,
                "usual",
                accepted.get((x.category_id, x.direction, "usual")),
                _cents(x.usual_proposed),
            )
            for x in _month_lines(found, month)
        ]
        rows.append(
            (
                None,
                "expense",
                "contingency",
                accepted.get((None, "expense", "contingency")),
                _cents(found.contingency),
            )
        )
        out = []
        for category_id, direction, kind, was, now in rows:
            with calc_context():
                gap = abs(now - (was or ZERO))
                far = gap > CHANGE_AMOUNT and gap > CHANGE_SHARE * (was or ZERO)
            if far:
                out.append(
                    {
                        "category_id": category_id,
                        "direction": direction,
                        "kind": kind,
                        "from": None if was is None else _text(was),
                        "to": _text(now),
                    }
                )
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


def _bar(spent: Decimal, normal: Decimal, budget: Decimal) -> dict[str, str]:
    """Positions in percent of the drawing; the longest of the three takes it whole."""
    scale = max(spent, normal, budget, CENT)
    with calc_context():
        return {
            name: str(max(ZERO, value * 100 / scale).quantize(CENT))
            for name, value in (("spent", spent), ("normal", normal), ("budget", budget))
        }


__all__ = ["BudgetError", "BudgetService", "LineInput"]
