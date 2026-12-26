"""The withholding rules (by country, with an override per account) and which one applies to an
account on a date (0.1.0.dev15, migration 0020).

The rules of the household country apply to the accounts of institutions of that country (or of
no country). For a foreign institution nothing is expected until its account has its own rule.
"""

from __future__ import annotations

import builtins
import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import pairwise
from typing import Any, Final, Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc.withholding import Bracket, Schedule, in_force, single_rate
from app.core.roles import require_admin, require_viewer
from app.core.types import Actor
from app.db import models as m
from app.db.audit import acting_as
from app.db.repository import deposit_withholding_pct
from app.wealth.errors import WealthError

KINDS: Final = ("interest", "dividend", "fund", "government_debt")
BRACKETS_MAX: Final = 8
RULES_MAX: Final = 200  # schedules (scope, kind and date), all together

Status = Literal["rule", "foreign", "none"]


def household_country(session: Session) -> str | None:
    raw = session.scalar(select(m.Setting.value).where(m.Setting.key == "default_country"))
    if raw is None:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    return value if isinstance(value, str) and len(value) == 2 else None


@dataclass(frozen=True)
class Rules:
    country: str | None
    general: dict[str, list[Schedule]]  # kind -> schedules of the household country
    own: dict[tuple[int, str], list[Schedule]]  # (account, kind)
    accounts: dict[int, tuple[int, str | None]]  # account -> (institution, its country)

    def foreign(self, account_id: int) -> bool:
        known = self.accounts.get(account_id)
        return (
            known is not None
            and known[1] is not None
            and self.country is not None
            and known[1] != self.country
        )

    def schedule(self, account_id: int, kind: str, on: date) -> tuple[Schedule | None, Status]:
        found = in_force(self.own.get((account_id, kind), []), on)
        if found is not None:
            return found, "rule"
        if self.foreign(account_id):
            return None, "foreign"
        found = in_force(self.general.get(kind, []), on)
        return found, "none" if found is None else "rule"


def _schedules(rows: Sequence[m.WithholdingRule]) -> list[Schedule]:
    grouped: dict[date, list[m.WithholdingRule]] = {}
    for row in rows:
        grouped.setdefault(row.effective_from, []).append(row)
    return [
        Schedule(
            on,
            tuple(
                Bracket(r.from_amount, r.rate_pct)
                for r in sorted(group, key=lambda r: r.from_amount)
            ),
            "year" if group[0].basis == "year" else "payment",
            group[0].withholds,
        )
        for on, group in grouped.items()
    ]


def load_rules(session: Session) -> Rules:
    country = household_country(session)
    general: dict[str, list[m.WithholdingRule]] = {}
    own: dict[tuple[int, str], list[m.WithholdingRule]] = {}
    for row in session.scalars(select(m.WithholdingRule)):
        if row.account_id is not None:
            own.setdefault((row.account_id, row.kind), []).append(row)
        elif row.country == country:
            general.setdefault(row.kind, []).append(row)
    accounts = {
        account: (institution, inst_country)
        for account, institution, inst_country in session.execute(
            select(m.Account.id, m.Account.institution_id, m.Institution.country).join(
                m.Institution, m.Institution.id == m.Account.institution_id
            )
        )
    }
    return Rules(
        country,
        {k: _schedules(v) for k, v in general.items()},
        {k: _schedules(v) for k, v in own.items()},
        accounts,
    )


def default_deposit_pct(
    session: Session, rules: Rules, account_id: int, on: date
) -> Decimal | None:
    """The percentage of a new deposit when none is typed: the rule of its account, else (for a
    national institution) the value of the settings, else the rate of the country."""
    own = in_force(rules.own.get((account_id, "interest"), []), on)
    if own is not None:
        return single_rate(own)
    if rules.foreign(account_id):
        return None
    if session.get(m.Setting, "deposit_withholding_pct") is not None:
        return deposit_withholding_pct(session)
    found, _status = rules.schedule(account_id, "interest", on)
    return None if found is None else single_rate(found)


@dataclass(frozen=True)
class RuleInput:
    kind: str
    effective_from: date
    brackets: tuple[tuple[Decimal, Decimal], ...]  # (from amount, rate)
    account_id: int | None = None
    basis: str = "payment"
    withholds: bool = True


def _schedule_count(session: Session) -> int:
    rule = m.WithholdingRule
    keys = select(rule.country, rule.account_id, rule.kind, rule.effective_from).distinct()
    return int(session.scalar(select(func.count()).select_from(keys.subquery())) or 0)


class WithholdingService:
    def __init__(self, factory: sessionmaker[Session]) -> None:
        self._factory = factory

    def page(self, actor: Actor) -> dict[str, Any]:
        require_viewer(actor)
        with self._factory() as session:
            country = household_country(session)
            grouped: dict[tuple[str, int, str, date], builtins.list[m.WithholdingRule]] = {}
            for row in session.scalars(
                select(m.WithholdingRule).order_by(m.WithholdingRule.from_amount)
            ):
                key = (row.country or "", row.account_id or 0, row.kind, row.effective_from)
                grouped.setdefault(key, []).append(row)
        rules = [
            {
                "country": c or None,
                "account_id": a or None,
                "kind": kind,
                "effective_from": on,
                "basis": rows[0].basis,
                "withholds": rows[0].withholds,
                "brackets": [
                    {"from_amount": format(r.from_amount, "f"), "rate_pct": format(r.rate_pct, "f")}
                    for r in rows
                ],
            }
            for (c, a, kind, on), rows in sorted(grouped.items())
        ]
        return {"country": country, "rules": rules}

    @staticmethod
    def _scope(session: Session, account_id: int | None) -> tuple[str | None, int | None]:
        if account_id is None:
            country = household_country(session)
            if country is None:
                raise WealthError("E_TAX_COUNTRY")
            return country, None
        if session.get(m.Account, account_id) is None:
            raise WealthError("E_UNKNOWN_ACCOUNT", field="account_id")
        return None, account_id

    @staticmethod
    def _rows(
        session: Session, country: str | None, account_id: int | None, kind: str, on: date
    ) -> builtins.list[m.WithholdingRule]:
        query = select(m.WithholdingRule).where(
            m.WithholdingRule.kind == kind, m.WithholdingRule.effective_from == on
        )
        if account_id is None:
            query = query.where(m.WithholdingRule.country == country)
        else:
            query = query.where(m.WithholdingRule.account_id == account_id)
        return builtins.list(session.scalars(query))

    def save(self, actor: Actor, body: RuleInput) -> None:
        """Write one schedule, replacing the one of the same scope, kind and date."""
        require_admin(actor)
        starts = [f for f, _ in body.brackets]
        if (
            body.kind not in KINDS
            or body.basis not in ("payment", "year")
            or not 1 <= len(body.brackets) <= BRACKETS_MAX
            or starts[0] != 0
            or any(b <= a for a, b in pairwise(starts))
        ):
            raise WealthError("E_TAX_BRACKETS", field="brackets")
        with acting_as(actor), self._factory.begin() as session:
            country, account_id = self._scope(session, body.account_id)
            replaced = self._rows(session, country, account_id, body.kind, body.effective_from)
            if not replaced and _schedule_count(session) >= RULES_MAX:
                raise WealthError("E_TAX_RULES_MAX")
            for row in replaced:
                session.delete(row)
            session.flush()
            for from_amount, rate in body.brackets:
                session.add(
                    m.WithholdingRule(
                        country=country,
                        account_id=account_id,
                        kind=body.kind,
                        effective_from=body.effective_from,
                        basis=body.basis,
                        withholds=body.withholds,
                        from_amount=from_amount,
                        rate_pct=rate,
                        created_by=f"{actor.kind}:{actor.id or ''}",
                    )
                )

    def delete(
        self, actor: Actor, *, country: str | None, account_id: int | None, kind: str, on: date
    ) -> None:
        require_admin(actor)
        if (country is None) == (account_id is None):
            raise WealthError("E_VALIDATION", field="country")
        with acting_as(actor), self._factory.begin() as session:
            rows = self._rows(session, country, account_id, kind, on)
            if not rows:
                raise WealthError("E_TAX_RULE_NOT_FOUND")
            for row in rows:
                session.delete(row)
