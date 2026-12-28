"""The observations of a month (SPEC 16.3.7): what the rules of `app.core.calc.observations` need,
their names and links, and those the user does not want to see again. Nothing is stored but the
dismissals.

Roles (SPEC 9.1): ``viewer`` and ``admin`` read, only ``admin`` dismisses.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field, fields
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Final
from urllib.parse import urlencode

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.budget.estimates import BudgetEstimates, group_text
from app.budget.recurring import Payee, answers, payees, price_changed
from app.cashflow.counted import load_counted
from app.cashflow.counterparties import effective_groups
from app.cashflow.errors import CashflowDomainError
from app.cashflow.keys import cp_key
from app.core.calc.cashflow import add_months, month_end, month_start
from app.core.calc.extraordinary import suggest_extraordinary
from app.core.calc.numeric import calc_context
from app.core.calc.observations import (
    MAX_SHOWN,
    SMALL_UNDER,
    Closing,
    Observation,
    ObservationInput,
    Rise,
    Spend,
    observe,
    shown,
)
from app.core.calc.recurring import RecurringSeries
from app.core.roles import require_admin, require_viewer
from app.core.types import Actor
from app.db import models as m
from app.db.audit import acting_as
from app.db.category_catalog import category_display_name
from app.db.clock import local_today_factory
from app.db.generation_cache import GenerationCache
from app.db.repository import base_currency
from app.wealth.splits import BANK_FEES_KEY

E_NOT_FOUND: Final = "E_OBSERVATION_NOT_FOUND"
# the growth looks 12 months back, and what is extraordinary there a year further
HISTORY_MONTHS: Final = 25
# about what is charged again and again: with the recurring expenses. The others, in the reports
CHARGES: Final = frozenset({"price_rise", "double_charge"})
SPENDING: Final = frozenset({"growth", "overrun", "small_purchases", "bank_fees"})
_STORED: Final = Decimal("0.0001")
_LOCALES: Final = ("es", "en")


@dataclass(frozen=True)
class NamedObservation(Observation):
    """With what the screen writes: the base currency, the category in each language, the payee
    and the address of its movements (without the base path)."""

    names: Mapping[str, str] = field(default_factory=dict)
    label: str = ""
    href: str = ""
    base: str = ""


class Observations:
    def __init__(
        self,
        factory: sessionmaker[Session],
        estimates: BudgetEstimates,
        *,
        secret: bytes,
        today: Callable[[], date] | None = None,
    ) -> None:
        self._factory = factory
        self._estimates = estimates
        self._secret = secret
        self._today = today or local_today_factory(factory)
        self._found: GenerationCache[tuple[date, date], tuple[NamedObservation, ...]] = (
            GenerationCache(8)
        )

    def top(
        self,
        actor: Actor,
        month: date,
        limit: int = MAX_SHOWN,
        *,
        kinds: Collection[str] | None = None,
    ) -> list[NamedObservation]:
        """The ones that matter most; with `kinds`, only of those."""
        require_viewer(actor)
        found = [
            x for x in self._all(actor, month_start(month)) if kinds is None or x.kind in kinds
        ]
        with self._factory() as session:
            dismissed = {
                (x.kind.value, x.subject): x.amount
                for x in session.scalars(select(m.ObservationDismissal))
            }
        return shown(found, dismissed, limit)  # type: ignore[return-value]

    def dismiss(self, actor: Actor, kind: str, subject: str, month: date) -> None:
        """Not again, unless its figure gets worse than the one it has now."""
        require_admin(actor)
        found = next(
            (
                x
                for x in self._all(actor, month_start(month))
                if x.kind == kind and x.subject == subject
            ),
            None,
        )
        if found is None:
            raise CashflowDomainError(E_NOT_FOUND)
        with calc_context():
            figure = found.figure.quantize(_STORED, rounding=ROUND_HALF_EVEN)
        with acting_as(actor), self._factory.begin() as session:
            row = session.scalar(
                select(m.ObservationDismissal).where(
                    m.ObservationDismissal.kind == m.ObservationKind(kind),
                    m.ObservationDismissal.subject == subject,
                )
            )
            if row is None:
                row = m.ObservationDismissal(kind=m.ObservationKind(kind), subject=subject)
                session.add(row)
            row.amount = figure

    # ------------------------------------------------------------------ reading

    def _all(self, actor: Actor, month: date) -> tuple[NamedObservation, ...]:
        today = self._today()
        if month > month_start(today):
            return ()
        return self._found.get((today, month), lambda: self._build(actor, month, today))

    def _build(self, actor: Actor, month: date, today: date) -> tuple[NamedObservation, ...]:
        # before any session of this service: the estimates open their own
        series = [s for s in self._estimates.series(actor) if s.direction == "expense"]
        closings: list[Closing] = []
        if month == month_start(today):
            closings = [
                Closing(x.category_id, x.closing, x.budget)
                for x in self._estimates.pace(actor, month).lines
                if x.direction == "expense" and x.category_id is not None
            ]
        with self._factory() as session:
            data = self._input(session, month, today, series, closings)
            found = observe(data)
            return tuple(self._named(session, found, base_currency(session)))

    def _input(
        self,
        session: Session,
        month: date,
        today: date,
        series: list[RecurringSeries],
        closings: list[Closing],
    ) -> ObservationInput:
        counted = load_counted(
            session,
            self._secret,
            text_keys=True,
            since=add_months(month, -HISTORY_MONTHS),
            until=min(today, month_end(month)),
        )
        chosen = {
            movement: counted_in
            for movement, counted_in in session.execute(
                select(m.Movement.id, m.Movement.budget_month).where(
                    m.Movement.budget_month.is_not(None)
                )
            )
        }
        ordinary = set(
            session.scalars(select(m.Movement.id).where(m.Movement.extraordinary == "no"))
        )
        repeated = {c.movement_id for s in series for c in s.charges}
        suggested = set(suggest_extraordinary(counted.rows, counted.categories))
        apart = suggested - ordinary - repeated
        groups = self._group_keys(session)
        of_group = {text: groups[i] for text, i in effective_groups(session).items()}
        fees = session.scalar(select(m.Category.id).where(m.Category.system_key == BANK_FEES_KEY))

        def top(category_id: int | None) -> int | None:
            info = None if category_id is None else counted.categories.get(category_id)
            return category_id if info is None or info.parent_id is None else info.parent_id

        spends = []
        for r in counted.rows:
            if r.side != "expense":
                continue
            category = top(r.category_id)
            key = r.text_key
            spends.append(
                Spend(
                    r.movement_id,
                    r.on,
                    chosen.get(r.movement_id) or month_start(r.on),
                    category,
                    r.value,
                    abs(r.amount),
                    r.currency,
                    None if key is None else of_group.get(key, key),
                    extraordinary=r.extraordinary or r.movement_id in apart,
                    fee=fees is not None and (r.category_id == fees or category == fees),
                )
            )
        said = answers(session)
        rises = []
        for s in series:
            change = s.price_change
            answer = said.get((s.key[0], s.key[1], s.currency))
            kept = answer is not None and answer.answer.value == "keep"
            if change is None or (answer is not None and kept and not price_changed(s, answer)):
                continue
            if month < month_start(today) and month_start(change.on) != month:
                continue
            if change.on > month_end(month):
                continue
            last = s.charges[-1]
            with calc_context():
                rate = last.amount_base / last.amount
            rises.append(
                Rise(
                    cp_key(self._secret, f"{s.key[0]} {s.key[1]} {s.currency}", field="text"),
                    change.before,
                    change.after,
                    change.on,
                    s.per_year,
                    s.currency,
                    rate,
                    payee=s.key[1],
                )
            )
        return ObservationInput(month, spends, counted.first_month, closings, rises)

    def _group_keys(self, session: Session) -> dict[int, str]:
        return {
            ident: cp_key(self._secret, group_text(ident, created), field="text")
            for ident, created in session.execute(
                select(m.CounterpartyGroup.id, m.CounterpartyGroup.created_at)
            )
        }

    def _named(
        self, session: Session, found: list[Observation], base: str
    ) -> list[NamedObservation]:
        groups = set(self._group_keys(session).values())
        wanted = {
            ("group" if x.payee in groups else "text", x.payee)
            for x in found
            if x.payee is not None
        }
        known: dict[str, Payee] = {
            key: payee for (_, key), payee in payees(session, self._secret, wanted).items()
        }
        categories = {
            c.id: (c.system_key, c.name)
            for c in session.scalars(
                select(m.Category).where(
                    m.Category.id.in_([x.category_id for x in found if x.category_id])
                )
            )
        }
        fees = session.scalar(select(m.Category.id).where(m.Category.system_key == BANK_FEES_KEY))
        out = []
        for x in found:
            names: dict[str, str] = {}
            if x.category_id is not None:
                system_key, name = categories[x.category_id]
                names = {lang: category_display_name(system_key, name, lang) for lang in _LOCALES}
            payee = None if x.payee is None else known.get(x.payee)
            out.append(
                NamedObservation(
                    **{f.name: getattr(x, f.name) for f in fields(x)},
                    names=names,
                    label="" if payee is None else payee.label,
                    href=_href(x, payee, fees),
                    base=base,
                )
            )
        return out


def _href(x: Observation, payee: Payee | None, fees: int | None) -> str:
    """The movements behind an observation: ids and keys only, never a text."""
    query: dict[str, str | int] = {}
    start, end = x.month, month_end(x.month)
    if x.category_id is not None:
        query = {"category": x.category_id, "children": 1, "counted": 1}
        if x.kind == "growth":
            start, end = add_months(x.month, -3), x.month - timedelta(days=1)
    elif x.payee is not None:
        if payee is not None and payee.group_id is not None:
            query = {"cpg": payee.group_id}
        else:
            query = {"cpt": x.payee}
        if x.kind == "price_rise" or x.since is None:
            return "/movements?" + urlencode(query)
        start, end = x.since, x.since + timedelta(days=x.days)
    elif x.kind == "small_purchases":
        query = {"amount_max": str(SMALL_UNDER - Decimal("0.01")), "counted": 1}
    elif x.kind == "bank_fees" and fees is not None:
        query = {"category": fees, "children": 1, "counted": 1}
        start = x.month.replace(month=1)
    query |= {"from": start.isoformat(), "to": end.isoformat()}
    return "/movements?" + urlencode(query)


__all__ = ["NamedObservation", "Observations"]
