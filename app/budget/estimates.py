"""The estimate of the next months and the pace of a month (SPEC 16.3.2 to 16.3.4): what the pure
calculation of `app.core.calc.budget` needs, read once and kept in memory until the next write.
It writes nothing. The budget and the forecast read the same estimate.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Final, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow.counted import TextKey, live_links_condition, load_counted
from app.cashflow.counterparties import dismissed_pairs, effective_groups
from app.cashflow.keys import cp_key, naming_words, text_key
from app.core.calc.budget import (
    HISTORY_MONTHS,
    WINDOW_MONTHS,
    AcceptedAmount,
    Analysis,
    Estimate,
    EstimateInput,
    LoanCharge,
    LoanPaid,
    MonthPace,
    OneOff,
    SpecialAnswer,
    analyse,
    estimate_of,
    pace_of,
    series_of,
)
from app.core.calc.cashflow import (
    add_months,
    month_end,
    month_start,
    planned_in_base_lenient,
)
from app.core.calc.loan_links import loan_dues
from app.core.calc.loans import Schedule
from app.core.calc.model import CategoryInfo, CountedRow, Direction, FxMissing, FxSeries
from app.core.calc.numeric import ONE, ZERO, calc_context
from app.core.calc.recurring import SHIFT_DAYS, RecurringSeries, SeriesKey
from app.core.roles import require_viewer
from app.core.types import Actor
from app.db import models as m
from app.db.clock import local_today_factory
from app.db.generation_cache import GenerationCache
from app.db.repository import SqlLedgerRepository, balance_date
from app.wealth.common import loan_schedules
from app.wealth.forecast import forecast_loans
from app.wealth.splits import BANK_FEES_KEY, LOAN_INTEREST_KEY, load_splits

MONTHS: Final = 12
MAX_MONTHS: Final = 121  # the longest horizon of the forecast and the month after it
_KEPT: Final = 40  # a month and those of its chart, and a few more
PAST_SPANS: Final = (7, 32)  # months read at once: those of the chart, and all there are
_ANALYSES: Final = 3  # the budget, and the longest horizon and other window of the forecast
# A single charge of these may be a yearly one (16.3.3), or of a category inside them.
YEARLY_KEYS: Final = (
    "expense.insurance",
    "expense.taxes",
    "expense.leisure.subscriptions",
    "expense.housing.community_fees",
)

_Query = tuple[date, int, int]  # today, window and months


@dataclass(frozen=True)
class Outlook:
    """What the forecast takes from the budget: the estimate and, of the months where something
    has already come or gone, what is left of them."""

    estimate: Estimate
    left: dict[date, MonthPace]


def group_text(group_id: int, created_at: str) -> str:
    """What is hashed for a counterparty group. With its date: SQLite may give the number of an
    undone group to another one."""
    return f"group {group_id} {created_at}"


class BudgetEstimates:
    def __init__(
        self,
        factory: sessionmaker[Session],
        *,
        secret: bytes,
        today: Callable[[], date] | None = None,
        text_key_of: TextKey = text_key,
    ) -> None:
        self._factory = factory
        self._secret = secret
        self._text_key_of = text_key_of
        self._today = today or local_today_factory(factory)
        self._inputs: GenerationCache[date, EstimateInput] = GenerationCache(2)
        self._wide: GenerationCache[tuple[date, int], EstimateInput] = GenerationCache(1)
        self._analyses: GenerationCache[_Query, Analysis] = GenerationCache(_ANALYSES)
        self._estimates: GenerationCache[_Query, Estimate] = GenerationCache(_KEPT)
        self._paces: GenerationCache[tuple[date, date, int], MonthPace] = GenerationCache(_KEPT)
        self._series: GenerationCache[date, tuple[RecurringSeries, ...]] = GenerationCache(1)
        # one at a time: who asks for the same meanwhile waits for it. Never with a session open
        self._building = threading.RLock()

    # ------------------------------------------------------------------ public

    def estimate(self, actor: Actor) -> Estimate:
        """The next 12 months, the current one first."""
        require_viewer(actor)
        return self._estimate(self._today(), WINDOW_MONTHS, MONTHS)

    def pace(self, actor: Actor, month: date) -> MonthPace:
        """How `month` goes: with the plan that its own past gives, also if it has ended."""
        require_viewer(actor)
        return self._pace(self._today(), month_start(month), MONTHS)

    def series(self, actor: Actor) -> tuple[RecurringSeries, ...]:
        """Everything that repeats and is still alive, also what a planned item or a loan
        counts, without what the user said is not recurring."""
        require_viewer(actor)
        today = self._today()
        with self._building:
            return self._series.get(
                today, lambda: series_of(self._analysis(today, WINDOW_MONTHS, MONTHS))
            )

    def followed(self, actor: Actor) -> dict[str, int]:
        """`text_key` -> the group whose monthly bill it goes on with, not kept in it yet."""
        require_viewer(actor)
        today = self._today()
        with self._building:
            found = self._analysis(today, WINDOW_MONTHS, MONTHS).followed
        if not found:
            return {}
        with self._factory() as session:
            groups = _group_keys(session, self._secret)
        ids = {key: ident for ident, key in groups.items()}
        return {text: ids[key] for text, key in found.items() if key in ids}

    def single_expenses(self, actor: Actor, since: date, until: date) -> dict[int, Decimal]:
        """What was spent between two days (the last one out) that is no bill, planned item, loan
        nor of an item of one month: movement -> value."""
        require_viewer(actor)
        today = self._today()
        with self._building:
            a = self._analysis(today, WINDOW_MONTHS, MONTHS)
        known = {*a.recurring, *a.data.item_links, *a.assumed}
        return {
            r.movement_id: r.value
            for r in a.rows
            if since <= r.on < until
            and r.side == "expense"
            and r.part == "whole"
            and r.value > 0
            and r.movement_id not in known
        }

    def outlook(self, actor: Actor, *, months: int, window: int = WINDOW_MONTHS) -> Outlook:
        """For the forecast: `months` from the current one, and what is left of those that have
        begun or have something paid in advance."""
        require_viewer(actor)
        today = self._today()
        found = self._estimate(today, window, months)
        with self._building:
            data = self._input(today, window, months)
        current = month_start(today)
        begun = {
            current,
            add_months(current, 1),
            *data.months_chosen.values(),
            *(month_start(due) for _, due in data.item_links.values()),
            *(month_start(x.due) for x in data.loans_paid.values()),
            *(x.month for x in data.one_offs if x.movements),
        }
        left = {
            x: self._pace(today, x, months)
            for x in found.months
            if x in begun and window == WINDOW_MONTHS
        }
        return Outlook(found, left)

    # ------------------------------------------------------------------ memory

    def _input(self, today: date, window: int, months: int) -> EstimateInput:
        """The movements are read once for every window and horizon."""
        data = self._inputs.get(today, lambda: self._load(today, today))
        return replace(data, window=window, months=months)

    def _past_input(self, month: date, today: date) -> EstimateInput:
        """The history as it was at the end of `month`. The months of the screen are read once: the
        last ones, or, for an older one, as far as the budget goes back."""
        current = month_start(today)
        back = (current.year - month.year) * 12 + current.month - month.month
        span = next((x for x in PAST_SPANS if back <= x), back)
        wide = self._wide.get((today, span), lambda: self._load(today, today, span))
        plan_day = month_end(month)
        since = add_months(month, -HISTORY_MONTHS)
        until = min(today, plan_day + timedelta(days=SHIFT_DAYS))
        apart = {i for x in wide.one_offs if x.month >= month for i in x.movements}
        return replace(
            wide,
            today=plan_day,
            rows=[
                r
                for r in wide.rows
                if since <= r.on <= until
                or r.movement_id in apart
                or wide.months_chosen.get(r.movement_id) == month
            ],
        )

    def _analysis(self, today: date, window: int, months: int) -> Analysis:
        """The slow part, shared by the estimate, the pace of each month and the series."""
        return self._analyses.get(
            (today, window, months), lambda: analyse(self._input(today, window, months))
        )

    def _estimate(self, today: date, window: int, months: int) -> Estimate:
        with self._building:
            return self._estimates.get(
                (today, window, months), lambda: estimate_of(self._analysis(today, window, months))
            )

    def _pace(self, today: date, month: date, months: int) -> MonthPace:
        def build() -> MonthPace:
            current = month_start(today)
            if month < current:
                a = analyse(replace(self._past_input(month, today), months=1))
                return pace_of(a, estimate_of(a), month, today)
            ahead = (month.year - current.year) * 12 + month.month - current.month
            span = max(months, min(ahead + 1, MAX_MONTHS))
            a = self._analysis(today, WINDOW_MONTHS, span)
            return pace_of(a, self._estimate(today, WINDOW_MONTHS, span), month, today)

        with self._building:
            return self._paces.get((today, month, months), build)

    # ------------------------------------------------------------------ reading

    def _load(self, plan_day: date, today: date, back: int = 0) -> EstimateInput:
        """The history as it was on `plan_day`, and what came up to `today` near its month; with
        `back`, also that of so many months before."""
        month = month_start(plan_day)
        since = add_months(month, -HISTORY_MONTHS - back)
        with self._factory() as session:
            counted = load_counted(
                session,
                self._secret,
                text_keys=True,
                text_key_of=self._text_key_of,
                since=since,
                until=min(today, month_end(plan_day) + timedelta(days=SHIFT_DAYS)),
            )
            chosen = {
                i: chosen_month
                for i, chosen_month in session.execute(
                    select(m.Movement.id, m.Movement.budget_month).where(
                        m.Movement.budget_month.is_not(None)
                    )
                )
                if chosen_month is not None
            }
            one_offs = _one_offs(session)
            known = {r.movement_id for r in counted.rows}
            # chosen for this month, or of something that is only of it, however far it was paid
            first = add_months(month, -back)
            wanted = {i for i, x in chosen.items() if first <= x <= month}
            wanted |= {i for x in one_offs if x.month >= first for i in x.movements}
            far = sorted(wanted - known)
            rows = counted.rows
            if far:
                rows = rows + [
                    r
                    for r in load_counted(
                        session,
                        self._secret,
                        text_keys=True,
                        text_key_of=self._text_key_of,
                        ids=far,
                    ).rows
                    if r.on <= today
                ]
            items = SqlLedgerRepository(self._factory).load_planned_items(session=session)
            converted, _ = planned_in_base_lenient(items, counted.base, counted.fx, today)
            item_links = {
                movement: (item, due)
                for movement, item, due in session.execute(
                    select(
                        m.PlannedLink.movement_id, m.PlannedLink.item_id, m.PlannedLink.due_on
                    ).where(live_links_condition())
                )
            }
            loans = forecast_loans(session, today)
            charges = _loan_charges(
                loans.rows, loans.schedules, counted.base, counted.fx, today,
                since, month_end(add_months(month, MAX_MONTHS)),
            )  # fmt: skip
            apart = _left_out(session)
            linked = set(
                (loan, kind.value, seq)
                for loan, kind, seq in session.execute(
                    select(m.LoanPaymentLink.loan_id, m.LoanPaymentLink.kind, m.LoanPaymentLink.seq)
                    .where(m.LoanPaymentLink.loan_id.in_(apart))
                    .where(m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED)
                )
            )
            loans_apart = _loan_charges(
                apart, list(loan_schedules(session, today, list(apart.values())).values()),
                counted.base, counted.fx, today,
                since, month_end(add_months(month, 1)),
            )  # fmt: skip
            keys = {
                key: ident
                for ident, key in session.execute(
                    select(m.Category.id, m.Category.system_key).where(
                        m.Category.system_key.in_([*YEARLY_KEYS, LOAN_INTEREST_KEY, BANK_FEES_KEY])
                    )
                )
            }
            groups = _group_keys(session, self._secret)
            return EstimateInput(
                today=plan_day,
                rows=rows,
                first_month=counted.first_month,
                categories=counted.categories,
                items=converted,
                item_links=item_links,
                repeated_items=frozenset(x.item_id for x in loans.duplicates),
                loans=charges,
                loans_paid=_loans_paid(session, loans.schedules, counted.base, counted.fx, apart),
                loans_apart=[x for x in loans_apart if x.ref not in linked],
                interest_category=keys.get(LOAN_INTEREST_KEY),
                fees_category=keys.get(BANK_FEES_KEY),
                groups={text: groups[ident] for text, ident in effective_groups(session).items()},
                words=_words(rows, counted.texts),
                told_apart=dismissed_pairs(session),
                not_recurring=_not_recurring(session),
                yearly_categories=_with_children(
                    counted.categories, {keys[k] for k in YEARLY_KEYS if k in keys}
                ),
                ordinary=frozenset(
                    session.scalars(select(m.Movement.id).where(m.Movement.extraordinary == "no"))
                ),
                months_chosen=chosen,
                data_until=_data_until(session, today),
                accepted=_accepted(session),
                specials=_special_answers(session),
                one_offs=one_offs,
            )


def _group_keys(session: Session, secret: bytes) -> dict[int, str]:
    return {
        ident: cp_key(secret, group_text(ident, created), field="text")
        for ident, created in session.execute(
            select(m.CounterpartyGroup.id, m.CounterpartyGroup.created_at)
        )
    }


def _words(
    rows: Sequence[CountedRow], texts: Mapping[int, tuple[str | None, str | None]]
) -> dict[str, tuple[str, ...]]:
    """text_key -> the words that name it, to compare them (SPEC 16.3.15). Only in memory."""
    out: dict[str, tuple[str, ...]] = {}
    for r in rows:
        if r.text_key is not None and r.text_key not in out and r.movement_id in texts:
            out[r.text_key] = naming_words(*texts[r.movement_id])
    return out


def _with_children(categories: dict[int, CategoryInfo], wanted: set[int]) -> frozenset[int]:
    return frozenset(c.id for c in categories.values() if c.id in wanted or c.parent_id in wanted)


def _data_until(session: Session, today: date) -> dict[int, date]:
    """How far each account is loaded: its last movement or the day the user said it is up to
    date, the later one. Nothing more is expected of an archived account."""
    day = balance_date()
    out = {
        account: last
        for account, last in session.execute(
            select(m.Movement.account_id, func.max(day))
            .where(day <= today)
            .group_by(m.Movement.account_id)
        )
    }
    for account, on in session.execute(
        select(m.AccountUpToDate.account_id, m.AccountUpToDate.on_date)
    ):
        said = min(on, today)
        out[account] = max(out.get(account, said), said)
    for account in session.scalars(select(m.Account.id).where(m.Account.archived_at.is_not(None))):
        if account in out:
            out[account] = today
    return out


def _loan_charges(
    rows: dict[int, m.Loan],
    schedules: list[Schedule],
    base: str,
    fx: FxSeries,
    today: date,
    start: date,
    end: date,
) -> list[LoanCharge]:
    """The dues of the loans of the forecast, with its rates: one without a rate is left out."""
    out: list[LoanCharge] = []
    for schedule in schedules:
        account = rows[schedule.terms.id].charge_account_id
        for x in loan_dues(schedule, account, start, end):
            try:
                rate = ONE if x.currency == base else fx.to_base(x.currency, today)[1]
            except FxMissing:
                break
            with calc_context():
                out.append(
                    LoanCharge(
                        x.key,
                        x.due,
                        x.principal * rate,
                        (x.expected - x.principal - x.fee) * rate,
                        x.fee * rate,
                        account,
                    )
                )
    return out


def _left_out(session: Session) -> dict[int, m.Loan]:
    """The loans that the user keeps out of the forecast."""
    rows = session.scalars(
        select(m.Loan).where(m.Loan.archived_at.is_(None), m.Loan.include_in_forecast.is_(False))
    )
    return {x.id: x for x in rows}


def _loans_paid(
    session: Session,
    schedules: list[Schedule],
    base: str,
    fx: FxSeries,
    left_out: Collection[int],
) -> dict[int, LoanPaid]:
    """What paid each due, and the money the loans brought in, which pays nothing. Without what
    paid a loan that the user keeps out of the forecast: nothing else counts its interest."""
    dues = {
        x.key: x.due
        for schedule in schedules
        for x in loan_dues(schedule, None, date.min, date.max)
    }
    links = m.LoanPaymentLink
    splits = load_splits(session).by_movement
    out: dict[int, LoanPaid] = {}
    for movement, loan, kind, seq, on, currency in session.execute(
        select(
            links.movement_id,
            links.loan_id,
            links.kind,
            links.seq,
            balance_date(),
            m.Movement.currency,
        )
        .join(m.Movement, m.Movement.id == links.movement_id)
        .where(links.status == m.LoanLinkStatus.APPLIED)
    ):
        ref = (loan, kind.value, seq)
        if kind is m.LoanDueKind.DISBURSEMENT:
            out[movement] = LoanPaid(ref, on, on, ZERO)
        elif movement in splits and loan not in left_out:
            # the rate exists: the interest of the same movement was converted with it
            rate = ONE if currency == base else fx.to_base(currency, on)[1]
            with calc_context():
                principal = splits[movement].principal * rate
            out[movement] = LoanPaid(ref, dues.get(ref, on), on, principal)
    return out


def _not_recurring(session: Session) -> frozenset[tuple[Direction, SeriesKey, str]]:
    answers = session.execute(
        select(
            m.RecurringAnswer.direction,
            m.RecurringAnswer.group_kind,
            m.RecurringAnswer.group_key,
            m.RecurringAnswer.currency,
        ).where(m.RecurringAnswer.answer == m.RecurringReply.NOT_RECURRING)
    )
    return frozenset((d.value, (kind.value, key), currency) for d, kind, key, currency in answers)


_DECIDED: Final[dict[m.BudgetLineKind, Literal["usual", "contingency", "total", "month"]]] = {
    m.BudgetLineKind.USUAL: "usual",
    m.BudgetLineKind.CONTINGENCY: "contingency",
    m.BudgetLineKind.TOTAL: "total",
    m.BudgetLineKind.MONTH: "month",
}


def _one_offs(session: Session) -> list[OneOff]:
    movements: dict[int, set[int]] = {}
    for item, movement in session.execute(
        select(m.BudgetOneOffMovement.one_off_id, m.BudgetOneOffMovement.movement_id)
    ):
        movements.setdefault(item, set()).add(movement)
    return [
        OneOff(x.id, x.month, x.amount, frozenset(movements.get(x.id, ())))
        for x in session.scalars(select(m.BudgetOneOff).order_by(m.BudgetOneOff.id))
    ]


def _accepted(session: Session) -> list[AcceptedAmount]:
    return [
        AcceptedAmount(
            _DECIDED[x.kind],
            x.category_id,
            x.direction.value,
            x.amount,
            x.valid_from,
        )
        for x in session.scalars(
            select(m.BudgetLine)
            .where(m.BudgetLine.kind != m.BudgetLineKind.LIMIT)
            .order_by(m.BudgetLine.id)
        )
    ]


def _special_answers(session: Session) -> list[SpecialAnswer]:
    """Those the user has answered; one kept as `possible` is still a question."""
    return [
        SpecialAnswer(
            x.category_id,
            x.group_key,
            x.direction.value,
            x.month_of_year,
            x.amount,
            x.state is m.BudgetSpecialState.ACCEPTED,
            x.valid_from,
        )
        for x in session.scalars(
            select(m.BudgetSpecial)
            .where(m.BudgetSpecial.state != m.BudgetSpecialState.POSSIBLE)
            .order_by(m.BudgetSpecial.id)
        )
    ]


__all__ = ["BudgetEstimates", "Outlook", "group_text"]
