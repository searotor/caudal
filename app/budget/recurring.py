"""The report of what is charged again and again (SPEC 16.3.6) and its three answers. The series
come from the estimate of the budget: nothing is detected here. An answer keeps a key, never the
text of a movement.

Roles (SPEC 9.1): ``viewer`` and ``admin`` read, only ``admin`` answers.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any, Final, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.budget.estimates import BudgetEstimates, group_text
from app.cashflow.categories import Categories
from app.cashflow.counted import counted_condition, load_counted
from app.cashflow.counterparties import effective_groups
from app.cashflow.errors import CashflowDomainError
from app.cashflow.keys import cp_key, text_key
from app.core.calc.numeric import calc_context
from app.core.calc.recurring import RecurringSeries
from app.core.roles import require_admin, require_viewer
from app.core.suggest import significant_words
from app.core.types import Actor
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.clock import local_today_factory
from app.db.repository import balance_date
from app.i18n import translations
from app.reports.export import ExportFormat, ReportTable, export_table, money_cell

E_NOT_FOUND: Final = "E_RECURRING_NOT_FOUND"
Reply = Literal["keep", "cancel", "not_recurring"]
GroupKindName = Literal["group", "text"]
Ident = tuple[str, str, str]  # group kind, key and currency


@dataclass(frozen=True)
class Payee:
    """Who a key stands for, to name it on the screen and to link to its movements."""

    label: str
    group_id: int | None = None


def payees(session: Session, secret: bytes, wanted: set[tuple[str, str]]) -> dict[Any, Payee]:
    """(group kind, key) -> the name of the group, or the latest text of that key."""
    out: dict[Any, Payee] = {}
    groups = {key for kind, key in wanted if kind == "group"}
    if groups:
        rows = session.execute(
            select(m.CounterpartyGroup.id, m.CounterpartyGroup.created_at, m.CounterpartyGroup.name)
        )
        for ident, created, name in rows:
            key = cp_key(secret, group_text(ident, created), field="text")
            if key in groups:
                out[("group", key)] = Payee(name, ident)
    texts = {key for kind, key in wanted if kind == "text"}
    if texts:
        found = session.execute(
            select(m.Movement.counterparty, m.Movement.description)
            .where(counted_condition())
            .order_by(balance_date().desc(), m.Movement.id.desc())
        )
        seen: set[tuple[str | None, str | None]] = set()
        for party, concept in found:
            if (party, concept) in seen:
                continue
            seen.add((party, concept))
            found_key = text_key(secret, party, concept)
            if found_key in texts and ("text", found_key) not in out:
                written = party if significant_words(party) else concept
                out[("text", found_key)] = Payee(written or "")
                texts.discard(found_key)
                if not texts:
                    break
    return out


def answers(session: Session) -> dict[Ident, m.RecurringAnswer]:
    rows = session.scalars(
        select(m.RecurringAnswer)
        .where(m.RecurringAnswer.direction == m.PlannedDirection.EXPENSE)
        .order_by(m.RecurringAnswer.id)
    )
    return {(x.group_kind.value, x.group_key, x.currency): x for x in rows}


def price_changed(s: RecurringSeries, answer: m.RecurringAnswer) -> bool:
    """A variable amount changes every time: that is not a new price."""
    return not s.variable and s.last_amount != answer.amount


class RecurringService:
    def __init__(
        self,
        factory: sessionmaker[Session],
        estimates: BudgetEstimates,
        categories: Categories,
        *,
        secret: bytes,
        today: Callable[[], date] | None = None,
    ) -> None:
        self._factory = factory
        self._estimates = estimates
        self._categories = categories
        self._secret = secret
        self._today = today or local_today_factory(factory)

    # ------------------------------------------------------------------ reads

    def _expenses(self, actor: Actor) -> dict[Ident, RecurringSeries]:
        return {
            (s.key[0], s.key[1], s.currency): s
            for s in self._estimates.series(actor)
            if s.direction == "expense"
        }

    def report(self, actor: Actor, locale: str) -> dict[str, Any]:
        """`items`: what repeats, the dearest a year first. `others`: the answers that have no
        series on the list, to undo them. `charged`: cancelled and charged again."""
        require_viewer(actor)
        today = self._today()
        series = self._expenses(actor)
        names = {
            c.id: c.full_name
            for c in self._categories.tree(actor, locale, include_archived=True, today=today)
        }
        with self._factory() as session:
            said = answers(session)
            known = payees(session, self._secret, {(i[0], i[1]) for i in [*series, *said]})
            charged = self._charged_again(session, said)

        def who(ident: Ident) -> dict[str, Any]:
            found = known.get(ident[:2])
            return {
                "group_kind": ident[0],
                "group_key": ident[1],
                "currency": ident[2],
                "label": None if found is None else found.label,
                "group_id": None if found is None else found.group_id,
            }

        items: list[tuple[Decimal, dict[str, Any]]] = []
        for ident, s in series.items():
            answer = said.get(ident)
            kept = answer is not None and answer.answer.value == "keep"
            changed = answer is not None and kept and price_changed(s, answer)
            last = s.charges[-1]
            change = s.price_change
            with calc_context():
                yearly = s.last_amount * s.per_year
                in_base = last.amount_base * s.per_year
            items.append(
                (
                    in_base,
                    {
                        **who(ident),
                        "category": None if s.category_id is None else names.get(s.category_id),
                        "periodicity": s.periodicity,
                        "variable": s.variable,
                        "per_period": s.per_period,
                        "per_year": s.per_year,
                        "possible": s.possible,
                        "last_amount": s.last_amount,
                        "last_on": last.on,
                        "yearly": yearly,
                        "next_due": s.next_due(today),
                        "price_change": None
                        if change is None or (kept and not changed)
                        else {"before": change.before, "after": change.after, "on": change.on},
                        "answer": None if answer is None else answer.answer.value,
                        "answered_on": None if answer is None else answer.answered_on,
                        "answered_amount": None if answer is None else answer.amount,
                        "changed": changed,
                        "charged_again": ident in charged,
                    },
                )
            )
        items.sort(key=lambda x: (-x[0], (x[1]["label"] or "").casefold(), x[1]["group_key"]))
        return {
            "items": [x for _, x in items],
            "others": [
                {
                    **who(ident),
                    "answer": a.answer.value,
                    "answered_on": a.answered_on,
                    "answered_amount": a.amount,
                }
                for ident, a in said.items()
                if ident not in series
            ],
            "charged": [
                {**who(ident), "on": on, "amount": amount}
                for ident, (on, amount) in charged.items()
            ],
        }

    def _charged_again(
        self, session: Session, said: Mapping[Ident, m.RecurringAnswer]
    ) -> dict[Ident, tuple[date, Decimal]]:
        """The last charge dated after the answer of each one the user was going to cancel,
        whether or not it still looks like a series."""
        cancelled = {i: a.answered_on for i, a in said.items() if a.answer.value == "cancel"}
        if not cancelled:
            return {}
        rows = load_counted(
            session,
            self._secret,
            text_keys=True,
            since=min(cancelled.values()),
            until=self._today(),
        ).rows
        groups = {
            ident: cp_key(self._secret, group_text(ident, created), field="text")
            for ident, created in session.execute(
                select(m.CounterpartyGroup.id, m.CounterpartyGroup.created_at)
            )
        }
        group_of = {text: groups[i] for text, i in effective_groups(session).items()}
        out: dict[Ident, tuple[date, Decimal]] = {}
        for r in rows:  # by date: the last one stays
            if r.side != "expense" or r.value <= 0 or r.text_key is None:
                continue
            group = group_of.get(r.text_key)
            found = [("text", r.text_key, r.currency)]
            if group is not None:
                found.append(("group", group, r.currency))
            for ident in found:
                if ident in cancelled and r.on > cancelled[ident]:
                    out[ident] = (r.on, abs(r.amount))
        return out

    def export(self, actor: Actor, fmt: ExportFormat, *, locale: str) -> tuple[bytes, str]:
        require_viewer(actor)
        _ = translations(locale).gettext
        data = self.report(actor, locale)
        periods = {
            "monthly": _("Monthly"),
            "quarterly": _("Quarterly"),
            "yearly": _("Yearly"),
        }
        said = {
            "keep": _("I keep it"),
            "cancel": _("I am going to cancel it"),
            "not_recurring": _("It is not recurring"),
            None: "",
        }
        header = [
            _("Name"), _("Category"), _("How often"), _("Charges a year"), _("Last charge"),
            _("Last amount"), _("A year"), _("Currency"), _("Price before"), _("Next charge"),
            _("Your answer"),
        ]  # fmt: skip
        body: list[list[str | Decimal | date | None]] = [
            [
                x["label"],
                x["category"],
                _("Possible yearly") if x["possible"] else periods[x["periodicity"]],
                Decimal(x["per_year"]),
                x["last_on"],
                money_cell(x["last_amount"]),
                money_cell(x["yearly"]),
                x["currency"],
                None if x["price_change"] is None else money_cell(x["price_change"]["before"]),
                x["next_due"],
                said[x["answer"]],
            ]
            for x in data["items"]
        ]
        with self._factory.begin() as session:
            write_audit(
                session.connection(),
                AuditAction.LIST_EXPORT,
                object_type="recurring",
                detail={"format": fmt, "rows": len(body)},
                actor=actor,
            )
        return export_table("recurring", ReportTable(header, body), fmt, locale=locale)

    # ------------------------------------------------------------------ writes

    def answer(
        self, actor: Actor, kind: GroupKindName, key: str, currency: str, reply: Reply
    ) -> None:
        """What the user says about a series of the list, with its price today. A new answer
        takes the place of the one before."""
        require_admin(actor)
        s = self._expenses(actor).get((kind, key, currency))
        if s is None:
            raise CashflowDomainError(E_NOT_FOUND)
        today = self._today()
        with acting_as(actor), self._factory.begin() as session:
            row = answers(session).get((kind, key, currency))
            if row is None:
                row = m.RecurringAnswer(
                    direction=m.PlannedDirection.EXPENSE,
                    group_kind=m.RecurringGroupKind(kind),
                    group_key=key,
                    currency=currency,
                )
                session.add(row)
            row.answer = m.RecurringReply(reply)
            row.amount = s.last_amount
            row.answered_on = today

    def undo(self, actor: Actor, kind: GroupKindName, key: str, currency: str) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = answers(session).get((kind, key, currency))
            if row is None:
                raise CashflowDomainError(E_NOT_FOUND)
            session.delete(row)


__all__ = ["Payee", "RecurringService", "answers", "payees", "price_changed"]
