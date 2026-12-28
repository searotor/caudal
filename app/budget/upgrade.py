"""What 1.1.1 changes in what 1.1.0 stored (SPEC 16.3.14), once, at the first start:

1. The keys of the texts with the number of a receipt, now without its letters. What was joined,
   told apart or planned with the old key goes to the new one. «It is not recurring» does not:
   it was said of a bill that looked alone only because its text changed every month.
2. The accepted amounts, which were besides the bills, become the whole of each category. What
   an accepted category has in the current month and in the next ones does not change, not even
   by a cent. One that was never accepted follows what Caudal proposes, as before.

The totals are first kept month by month, in the same transaction as the keys, so a start that
is cut short leaves a budget with the same figures; the second step only writes them shorter.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from datetime import date
from decimal import Decimal
from typing import Final

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.budget.estimates import BudgetEstimates
from app.budget.service import VERSION_SETTING, BudgetService, budget_version
from app.cashflow.categories import Categories
from app.cashflow.keys import text_key, text_key_before
from app.core.calc.budget import EstimateLine
from app.core.calc.model import Direction
from app.core.calc.numeric import calc_context
from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from app.db.audit import acting_as
from app.db.clock import local_today_factory
from app.logging import log_event

_log = logging.getLogger("caudal.budget")

VERSION: Final = 2
CENT: Final = Decimal("0.01")
ZERO: Final = Decimal(0)
Key = tuple[int | None, Direction]


def upgrade_budget(
    factory: sessionmaker[Session], secret: bytes, today: Callable[[], date] | None = None
) -> bool:
    """Whether something had to be converted. Nothing is done twice."""
    today = today or local_today_factory(factory)
    with factory() as session:
        done = budget_version(session)
        if done >= VERSION:
            return False
        accepted = {
            (x.category_id, x.direction.value)
            for x in session.scalars(
                select(m.BudgetLine).where(m.BudgetLine.kind == m.BudgetLineKind.USUAL)
            )
        }
    if done < 1:
        totals: dict[Key, dict[date, Decimal]] = {}
        if accepted:
            before = BudgetEstimates(
                factory, secret=secret, today=today, text_key_of=text_key_before
            )
            # the months that have ended keep the plan they had
            BudgetService(
                factory,
                secret=secret,
                estimates=before,
                categories=Categories(factory),
                today=today,
                text_key_of=text_key_before,
            ).save_finished_months()
            for line in before.estimate(SYSTEM_ACTOR).lines:
                key: Key = (line.category_id, line.direction)
                # a month with an amount of its own keeps it: it was given after a start that failed
                if key in accepted and line.decided == "usual" and line.alone is None:
                    totals.setdefault(key, {})[line.month] = _cents(line.total)
        with acting_as(SYSTEM_ACTOR), factory.begin() as session:
            _move_keys(session, secret)
            _keep_totals(session, totals)
            _set_version(session, 1)
    found: dict[Key, list[EstimateLine]] = defaultdict(list)
    for line in BudgetEstimates(factory, secret=secret, today=today).estimate(SYSTEM_ACTOR).lines:
        found[(line.category_id, line.direction)].append(line)
    with acting_as(SYSTEM_ACTOR), factory.begin() as session:
        n = _write_shorter(session, found)
        _set_version(session, VERSION)
    log_event(_log, logging.INFO, "budget.upgrade", n=n)
    return True


def _set_version(session: Session, version: int) -> None:
    row = session.get(m.Setting, VERSION_SETTING)
    if row is None:
        session.add(m.Setting(key=VERSION_SETTING, value=str(version)))
    else:
        row.value = str(version)


def _cents(value: Decimal) -> Decimal:
    with calc_context():
        return value.quantize(CENT)


# ---------------------------------------------------------------- the amounts


def _keep_totals(session: Session, totals: Mapping[Key, Mapping[date, Decimal]]) -> None:
    """Each month with its own total, and nothing accepted before from now on."""
    if not totals:
        return
    first = min(month for months in totals.values() for month in months)
    old = session.scalars(
        select(m.BudgetLine).where(
            m.BudgetLine.kind == m.BudgetLineKind.USUAL, m.BudgetLine.valid_from >= first
        )
    )
    origin: dict[Key, m.BudgetOrigin] = {}
    for row in session.scalars(
        select(m.BudgetLine)
        .where(m.BudgetLine.kind == m.BudgetLineKind.USUAL, m.BudgetLine.valid_from <= first)
        .order_by(m.BudgetLine.valid_from)
    ):
        origin[(row.category_id, row.direction.value)] = row.origin
    for row in old.all():
        session.delete(row)
    session.flush()
    for (category_id, direction), months in totals.items():
        for month, amount in months.items():
            session.add(
                m.BudgetLine(
                    category_id=category_id,
                    direction=m.PlannedDirection(direction),
                    kind=m.BudgetLineKind.MONTH,
                    amount=amount,
                    origin=origin.get((category_id, direction), m.BudgetOrigin.EDITED),
                    valid_from=month,
                )
            )


def _write_shorter(session: Session, found: Mapping[Key, list[EstimateLine]]) -> int:
    """The totals as the amount of a normal month and its changes. A month whose total cannot be
    written that way, because what it has on top is more, keeps its own. So does a category with
    an amount given after a start that was cut short."""
    given = {
        (x.category_id, x.direction.value)
        for x in session.scalars(
            select(m.BudgetLine).where(m.BudgetLine.kind == m.BudgetLineKind.TOTAL)
        )
    }
    kept: dict[Key, list[m.BudgetLine]] = defaultdict(list)
    for row in session.scalars(
        select(m.BudgetLine)
        .where(m.BudgetLine.kind == m.BudgetLineKind.MONTH)
        .order_by(m.BudgetLine.valid_from)
    ):
        kept[(row.category_id, row.direction.value)].append(row)
    for (category_id, direction), rows in kept.items():
        if (category_id, direction) in given:
            continue
        lines = {x.month: x for x in found.get((category_id, direction), ())}
        amount: Decimal | None = None
        for row in rows:
            line = lines.get(row.valid_from)
            normal = None if line is None else _normal(row.amount, line.extra)
            if normal is None:
                if amount is not None:
                    continue
                normal = ZERO  # it is seen in no month: this one keeps its own
            else:
                session.delete(row)
            if normal != amount:
                session.add(
                    m.BudgetLine(
                        category_id=category_id,
                        direction=m.PlannedDirection(direction),
                        kind=m.BudgetLineKind.TOTAL,
                        amount=normal,
                        origin=row.origin,
                        valid_from=row.valid_from,
                    )
                )
                amount = normal
    return len(kept)


def _normal(total: Decimal, extra: Decimal) -> Decimal | None:
    """The amount of a normal month that gives that total to the cent, if any."""
    with calc_context():
        close = _cents(total - extra)
        for normal in (close, close - CENT, close + CENT):
            if normal >= 0 and _cents(normal + extra) == total:
                return normal
    return None


# ---------------------------------------------------------------- the keys


def _move_keys(session: Session, secret: bytes) -> None:
    moved: dict[str, Counter[str]] = defaultdict(Counter)
    same: set[str] = set()
    for party, concept in session.execute(
        select(m.Movement.counterparty, m.Movement.description).distinct()
    ):
        old = text_key_before(secret, party, concept)
        new = text_key(secret, party, concept)
        if old is None:
            continue
        if new is None or new == old:
            same.add(old)
        else:
            moved[old][new] += 1
    # an old key that some text still has stays where it is
    to = {old: max(new, key=lambda k: (new[k], k)) for old, new in moved.items() if old not in same}
    if not to:
        return
    alone = {new for new, n in Counter(to.values()).items() if n == 1}

    groups: dict[str, set[int]] = defaultdict(set)
    for row in session.scalars(
        select(m.CounterpartyGroupKey).order_by(
            m.CounterpartyGroupKey.group_id, m.CounterpartyGroupKey.text_key
        )
    ).all():
        if row.text_key in to:
            groups[to[row.text_key]].add(row.group_id)
            session.delete(row)
    session.flush()
    for key, group in groups.items():
        # texts the user put in different groups are not joined: they stay without one
        if len(group) == 1 and session.get(m.CounterpartyGroupKey, key) is None:
            session.add(m.CounterpartyGroupKey(text_key=key, group_id=min(group)))

    for pair in session.scalars(select(m.CounterpartyDismissal)).all():
        if pair.key_a in to or pair.key_b in to:
            a, b = sorted((to.get(pair.key_a, pair.key_a), to.get(pair.key_b, pair.key_b)))
            session.delete(pair)
            session.flush()
            if a != b and session.get(m.CounterpartyDismissal, (a, b)) is None:
                session.add(m.CounterpartyDismissal(key_a=a, key_b=b, created_at=pair.created_at))
                session.flush()

    for item in session.scalars(
        select(m.PlannedItem).where(m.PlannedItem.counterparty_key.in_(to))
    ).all():
        item.counterparty_key = to[item.counterparty_key or ""]

    said: dict[tuple[object, str, str], m.RecurringAnswer] = {}
    answers = session.scalars(
        select(m.RecurringAnswer)
        .where(m.RecurringAnswer.group_kind == m.RecurringGroupKind.TEXT)
        .order_by(m.RecurringAnswer.answered_on.desc(), m.RecurringAnswer.id.desc())
    ).all()
    for answer in answers:
        if answer.group_key not in to:
            said.setdefault((answer.direction, answer.group_key, answer.currency), answer)
    for answer in answers:
        if answer.group_key not in to:
            continue
        ident = (answer.direction, to[answer.group_key], answer.currency)
        if answer.answer is m.RecurringReply.NOT_RECURRING or ident in said:
            session.delete(answer)
        else:
            said[ident] = answer
    session.flush()
    for (_, key, _), answer in said.items():
        answer.group_key = key

    # what was said of several bills of a company, each one for its month, was said because they
    # looked like different ones: now they are one that repeats, and nothing has to be asked
    for special in session.scalars(
        select(m.BudgetSpecial)
        .where(m.BudgetSpecial.group_key.in_(to))
        .order_by(m.BudgetSpecial.id)
    ).all():
        new_key = to[special.group_key or ""]
        taken = session.scalar(
            select(m.BudgetSpecial.id).where(
                m.BudgetSpecial.group_key == new_key,
                m.BudgetSpecial.direction == special.direction,
                m.BudgetSpecial.month_of_year == special.month_of_year,
                m.BudgetSpecial.valid_from == special.valid_from,
            )
        )
        if new_key in alone and taken is None:
            special.group_key = new_key
            session.flush()
        else:
            session.delete(special)
    for dismissed in session.scalars(
        select(m.ForecastDismissal).where(
            m.ForecastDismissal.group_kind == m.GroupKind.COUNTERPARTY,
            m.ForecastDismissal.group_key.in_(to),
        )
    ).all():
        new_key = to[dismissed.group_key]
        taken = session.scalar(
            select(m.ForecastDismissal.id).where(
                m.ForecastDismissal.direction == dismissed.direction,
                m.ForecastDismissal.group_kind == m.GroupKind.COUNTERPARTY,
                m.ForecastDismissal.group_key == new_key,
            )
        )
        if new_key in alone and taken is None:
            dismissed.group_key = new_key
        else:
            session.delete(dismissed)


__all__ = ["upgrade_budget"]
