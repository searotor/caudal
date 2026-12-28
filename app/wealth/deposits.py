"""Term deposits inside a cash account (0.1.0.dev13): mark, close, renew, undo, and the
interest earned by the accounts and the deposits.

A deposit is a card joined to two real movements of its account: the withdrawal that opens it
and, at the maturity, the single entry that brings back the principal plus the net interest.
Nothing here changes a movement. While the deposit lasts its money still counts in the net worth
(the engine keeps it in transit in the account) and the cash balance stays the bank's one.
"""

from __future__ import annotations

import builtins
import heapq
from bisect import bisect_left, bisect_right
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Final, Literal

from sqlalchemy import Select, and_, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow.assignable import assignable_category_ids
from app.cashflow.counted import Counted, load_counted
from app.core.calc.cashflow import add_months
from app.core.calc.deposits import (
    DepositFigures,
    DepositTerms,
    Entry,
    close_proposals,
    figures,
)
from app.core.calc.interest import Entry as MoneyEntry
from app.core.calc.interest import match_withholdings
from app.core.calc.model import CountedRow
from app.core.calc.numeric import calc_context, q
from app.core.calc.withholding import agrees, exact_tax, expected_tax, is_usual
from app.core.roles import require_admin, require_viewer
from app.core.textnorm import search_fold
from app.core.types import Actor, MovementType
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.clock import local_today_factory
from app.db.generation_cache import GenerationCache, read_only
from app.db.repository import (
    SqlLedgerRepository,
    balance_date,
    categorizable_condition,
    deposit_withholding_pct,
)
from app.forecast.present import money
from app.reports.export import ReportTable, export_table
from app.wealth.errors import WealthError
from app.wealth.splits import BANK_FEES_KEY, DEPOSIT_INTEREST_KEY
from app.wealth.withholding import Rules, default_deposit_pct, load_rules

CANDIDATES_MAX: Final = 200  # withdrawals listed to be marked
BULK_MAX: Final = 200
PROPOSALS_MAX: Final = 500  # open deposits whose closing entry is looked for, newest first
SUGGEST_SCAN: Final = 1_000  # newest withdrawals looked at for the suggestions
RENEWAL_DAYS: Final = 3  # a deposit opened this close to the closing of another renews it
TAXES_KEY: Final = "expense.taxes"
TAXES_CHILD_KEY: Final = "expense.taxes.taxes"
CASH_TYPES: Final = (m.AccountType.CURRENT, m.AccountType.SAVINGS)
PICK_DAYS: Final = 31  # a charge chosen by hand may be this far from its interest
HINTS_PER_DAY: Final = 50  # interests of one account and day compared with each charge
YEARS_PER_PAGE: Final = 4  # years of interest looked at for one page of movements
PICKS_MAX: Final = 15  # charges offered per interest
CHARGE_TYPES: Final = (MovementType.WITHDRAWAL, MovementType.TAX, MovementType.FEE)


@dataclass(frozen=True)
class DepositInput:
    movement_id: int
    matures_on: date | None = None
    term_months: int | None = None
    rate_pct: Decimal | None = None
    gross_interest: Decimal | None = None
    renewed_from_id: int | None = None
    withholding_pct: Decimal | None = None  # None = the default of the account


@dataclass(frozen=True)
class DepositPatch:
    fields: frozenset[str]
    matures_on: date | None = None
    rate_pct: Decimal | None = None
    gross_interest: Decimal | None = None
    close_movement_id: int | None = None
    renewed_from_id: int | None = None
    withholding_pct: Decimal | None = None


def _withdrawal_condition() -> Any:
    """A plain withdrawal of a current or savings account: what can open a deposit."""
    return and_(
        m.Movement.type == MovementType.WITHDRAWAL,
        m.Movement.instrument_id.is_(None),
        m.Movement.amount < Decimal(0),
        m.Movement.account_id.in_(select(m.Account.id).where(m.Account.type.in_(CASH_TYPES))),
        m.Movement.id.not_in(select(m.Deposit.open_movement_id)),
        m.Movement.id.not_in(
            select(m.LoanPaymentLink.movement_id).where(
                m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED
            )
        ),
        m.Movement.id.not_in(_linked_elsewhere()),
    )


def _linked_elsewhere() -> Any:
    """Movements an applied planned link, an applied match or an advance already explains."""
    return (
        select(m.PlannedLink.movement_id)
        .where(m.PlannedLink.status == m.PlannedLinkStatus.APPLIED)
        .union(
            select(m.MovementMatch.first_id).where(m.MovementMatch.status == m.MatchStatus.APPLIED),
            select(m.MovementMatch.second_id).where(
                m.MovementMatch.status == m.MatchStatus.APPLIED,
                m.MovementMatch.second_id.is_not(None),
            ),
            select(m.AdvanceItem.movement_id),
        )
    )


def _taken_closes() -> Any:
    return select(m.Deposit.close_movement_id).where(m.Deposit.close_movement_id.is_not(None))


class DepositsService:
    def __init__(
        self, factory: sessionmaker[Session], *, today: Callable[[], date] | None = None
    ) -> None:
        self._factory = factory
        self._today = today or local_today_factory(factory)
        # (year, today) -> the list of each interest: it compares every interest with the charges
        # around it, so it is kept until the next write of data (1.0.0rc3)
        self._lists: GenerationCache[tuple[int, date], Mapping[str, Any]] = GenerationCache(8)
        self._cash: GenerationCache[tuple[int, date, date], tuple[CashResult, ...]] = (
            GenerationCache(32)
        )
        self._checks: GenerationCache[int, InterestChecks] = GenerationCache(8)
        # year -> what the three above and the Summary are made from; few, because each one
        # holds the movements of its year
        self._analyses: GenerationCache[int, _Analysis] = GenerationCache(3)

    # ------------------------------------------------------------------ reads

    def page(self, actor: Actor) -> dict[str, Any]:
        """Every deposit with its figures, the closing proposals and the suggested withdrawals
        (same concept as a deposit already marked)."""
        require_viewer(actor)
        today = self._today()
        with self._factory() as session:
            stored = session.get(m.Setting, "deposit_withholding_pct")
            pct = None if stored is None else deposit_withholding_pct(session) or Decimal(0)
            rules = load_rules(session)
            rows = list(session.scalars(select(m.Deposit).order_by(m.Deposit.opened_on.desc())))
            closes = _movements(session, [d.close_movement_id for d in rows if d.close_movement_id])
            opens = _movements(session, [d.open_movement_id for d in rows])
            still_open = [d for d in rows if d.close_movement_id is None][:PROPOSALS_MAX]
            proposals = self._proposals(session, still_open)
            suggested = self._suggested(session, opens.values())
        renewed = {d.renewed_from_id: d.id for d in rows if d.renewed_from_id is not None}
        items = [
            _deposit_view(d, opens.get(d.open_movement_id), closes.get(d.close_movement_id or 0),
                          rules, today, renewed.get(d.id))
            for d in rows
        ]  # fmt: skip
        by_id = {x["id"]: x for x in items}
        for p in proposals:
            by_id[p["deposit_id"]]["proposal"] = p
        return {
            "deposits": items,
            "open_count": sum(1 for x in items if x["status"] != "closed"),
            "proposals": proposals,
            "suggested": suggested,
            "withholding_pct": None if pct is None else format(pct, "f"),
        }

    def pending_closes(self, actor: Actor) -> int:
        """How many open deposits have a closing proposal: the ``proposals`` of ``page``."""
        require_viewer(actor)
        with self._factory() as session:
            still_open = session.scalars(
                select(m.Deposit)
                .where(m.Deposit.close_movement_id.is_(None))
                .order_by(m.Deposit.opened_on.desc())
                .limit(PROPOSALS_MAX)
            ).all()
            return len(self._proposals(session, still_open))

    def candidates(
        self,
        actor: Actor,
        *,
        search: str | None,
        account_id: int | None,
        start: date | None,
        end: date | None,
    ) -> dict[str, Any]:
        """Withdrawals that can open a deposit, newest first, at most `CANDIDATES_MAX`."""
        require_viewer(actor)
        conditions = [_withdrawal_condition()]
        if account_id is not None:
            conditions.append(m.Movement.account_id == account_id)
        if start is not None:
            conditions.append(m.Movement.trade_date >= start)
        if end is not None:
            conditions.append(m.Movement.trade_date <= end)
        needle = search_fold(search)
        if needle:
            conditions.append(
                or_(
                    func.caudal_fold(m.Movement.description).contains(needle, autoescape=True),
                    func.caudal_fold(m.Movement.counterparty).contains(needle, autoescape=True),
                )
            )
        with self._factory() as session:
            stored = session.get(m.Setting, "deposit_withholding_pct")
            pct = None if stored is None else deposit_withholding_pct(session) or Decimal(0)
            found = list(
                session.scalars(
                    select(m.Movement)
                    .where(*conditions)
                    .order_by(m.Movement.trade_date.desc(), m.Movement.id.desc())
                    .limit(CANDIDATES_MAX + 1)
                )
            )
        return {
            "candidates": [_movement_view(x) for x in found[:CANDIDATES_MAX]],
            "truncated": len(found) > CANDIDATES_MAX,
            "withholding_pct": None if pct is None else format(pct, "f"),
        }

    def _suggested(self, session: Session, opens: Any) -> builtins.list[dict[str, Any]]:
        """Unmarked withdrawals (among the newest `SUGGEST_SCAN`) whose concept is the one of a
        deposit already marked: the rule by concept, learned from the marks."""
        concepts = {c for c in (_concept(x) for x in opens) if c}
        if not concepts:
            return []
        found = session.scalars(
            select(m.Movement)
            .where(_withdrawal_condition())
            .order_by(m.Movement.trade_date.desc(), m.Movement.id.desc())
            .limit(SUGGEST_SCAN)
        )
        return [_movement_view(x) for x in found if _concept(x) in concepts][:CANDIDATES_MAX]

    def _proposals(
        self, session: Session, open_rows: Sequence[m.Deposit]
    ) -> builtins.list[dict[str, Any]]:
        if not open_rows:
            return []
        start = min(d.matures_on for d in open_rows) - timedelta(days=10)
        end = max(d.matures_on for d in open_rows) + timedelta(days=10)
        entries = [
            Entry(x.id, x.account_id, x.currency, x.trade_date, x.amount)
            for x in session.scalars(
                select(m.Movement)
                .where(
                    m.Movement.type == MovementType.CONTRIBUTION,
                    m.Movement.instrument_id.is_(None),
                    m.Movement.account_id.in_(sorted({d.account_id for d in open_rows})),
                    m.Movement.trade_date.between(start, end),
                    m.Movement.id.not_in(_taken_closes()),
                    m.Movement.id.not_in(select(m.AdvanceItem.movement_id)),
                )
                .order_by(m.Movement.trade_date, m.Movement.id)
                .limit(5_000)
            )
        ]
        terms = [_terms(d) for d in open_rows]
        return [
            {
                "deposit_id": p.deposit_id,
                "status": p.status,
                "entries": [
                    {"id": e.id, "on": e.on, "amount": money(e.amount), "currency": e.currency}
                    for e in p.entries
                ],
            }
            for p in close_proposals(terms, entries)
        ]

    # ------------------------------------------------------------------ writes

    def create(self, actor: Actor, body: DepositInput) -> int:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._new(session, body, actor)
            account, opened = row.account_id, row.opened_on
        self._invalidate(account, opened)
        return row.id

    def create_many(self, actor: Actor, bodies: Sequence[DepositInput]) -> int:
        require_admin(actor)
        if not bodies or len(bodies) > BULK_MAX:
            raise WealthError("E_VALIDATION", field="movement_ids")
        if len({b.movement_id for b in bodies}) != len(bodies):
            raise WealthError("E_VALIDATION", field="movement_ids")
        touched: dict[int, date] = {}
        with acting_as(actor), self._factory.begin() as session:
            for body in bodies:
                row = self._new(session, body, actor)
                first = touched.get(row.account_id)
                touched[row.account_id] = (
                    row.opened_on if first is None else min(first, row.opened_on)
                )
        for account, on in touched.items():
            self._invalidate(account, on)
        return len(bodies)

    def _new(self, session: Session, body: DepositInput, actor: Actor) -> m.Deposit:
        mv = session.scalar(
            select(m.Movement).where(m.Movement.id == body.movement_id, _withdrawal_condition())
        )
        if mv is None:
            if session.scalar(
                select(m.Deposit.id).where(m.Deposit.open_movement_id == body.movement_id)
            ):
                raise WealthError("E_DEPOSIT_TAKEN", field="movement_id")
            raise WealthError("E_DEPOSIT_NOT_ELIGIBLE", field="movement_id")
        matures = body.matures_on
        if matures is None and body.term_months is not None:
            matures = add_months(mv.trade_date, body.term_months)
        if matures is None or matures <= mv.trade_date:
            raise WealthError("E_DEPOSIT_DATES", field="matures_on")
        renewed = body.renewed_from_id
        if renewed is not None:
            self._check_renewal(session, renewed, mv)
        else:
            renewed = self._renewal_of(session, mv)
        row = m.Deposit(
            account_id=mv.account_id,
            open_movement_id=mv.id,
            close_movement_id=None,
            currency=mv.currency,
            principal=-mv.amount,
            opened_on=mv.trade_date,
            matures_on=matures,
            rate_pct=body.rate_pct,
            gross_interest=body.gross_interest,
            withholding_pct=(
                body.withholding_pct
                if body.withholding_pct is not None
                else default_deposit_pct(session, load_rules(session), mv.account_id, mv.trade_date)
            ),
            renewed_from_id=renewed,
            created_by=f"{actor.kind}:{actor.id or ''}",
        )
        session.add(row)
        session.flush()
        return row

    @staticmethod
    def _check_renewal(session: Session, renewed: int, mv: m.Movement) -> None:
        prev = session.get(m.Deposit, renewed)
        if prev is None or prev.account_id != mv.account_id or prev.opened_on >= mv.trade_date:
            raise WealthError("E_DEPOSIT_RENEWAL", field="renewed_from_id")
        if session.scalar(select(m.Deposit.id).where(m.Deposit.renewed_from_id == renewed)):
            raise WealthError("E_DEPOSIT_RENEWAL", field="renewed_from_id")

    @staticmethod
    def _renewal_of(session: Session, mv: m.Movement) -> int | None:
        """The one deposit of the account closed within `RENEWAL_DAYS` of this opening and not
        renewed yet: the new one renews it. None if there is none, or more than one."""
        close = m.Movement
        found = list(
            session.scalars(
                select(m.Deposit.id)
                .join(close, close.id == m.Deposit.close_movement_id)
                .where(
                    m.Deposit.account_id == mv.account_id,
                    close.trade_date.between(
                        mv.trade_date - timedelta(days=RENEWAL_DAYS),
                        mv.trade_date + timedelta(days=RENEWAL_DAYS),
                    ),
                    m.Deposit.id.not_in(
                        select(m.Deposit.renewed_from_id).where(
                            m.Deposit.renewed_from_id.is_not(None)
                        )
                    ),
                )
                .limit(2)
            )
        )
        return found[0] if len(found) == 1 else None

    def update(self, actor: Actor, deposit_id: int, patch: DepositPatch) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._deposit(session, deposit_id)
            if "matures_on" in patch.fields:
                if patch.matures_on is None or patch.matures_on <= row.opened_on:
                    raise WealthError("E_DEPOSIT_DATES", field="matures_on")
                row.matures_on = patch.matures_on
            if "rate_pct" in patch.fields:
                row.rate_pct = patch.rate_pct
            if "gross_interest" in patch.fields:
                row.gross_interest = patch.gross_interest
            if "withholding_pct" in patch.fields:
                row.withholding_pct = patch.withholding_pct
            if "renewed_from_id" in patch.fields:
                if patch.renewed_from_id is not None:
                    opened = session.get(m.Movement, row.open_movement_id)
                    if opened is None or patch.renewed_from_id == row.id:
                        raise WealthError("E_DEPOSIT_RENEWAL", field="renewed_from_id")
                    if patch.renewed_from_id != row.renewed_from_id:
                        self._check_renewal(session, patch.renewed_from_id, opened)
                row.renewed_from_id = patch.renewed_from_id
            if "close_movement_id" in patch.fields:
                self._set_close(session, row, patch.close_movement_id)
            account, opened_on = row.account_id, row.opened_on
        self._invalidate(account, opened_on)

    @staticmethod
    def _set_close(session: Session, row: m.Deposit, movement_id: int | None) -> None:
        if movement_id is None:
            row.close_movement_id = None
            return
        if movement_id == row.close_movement_id:
            return
        mv = session.get(m.Movement, movement_id)
        if (
            mv is None
            or mv.type is not MovementType.CONTRIBUTION
            or mv.instrument_id is not None
            or mv.account_id != row.account_id
            or mv.currency != row.currency
            or mv.amount < row.principal
            or mv.trade_date <= row.opened_on
        ):
            raise WealthError("E_DEPOSIT_NOT_ELIGIBLE", field="close_movement_id")
        taken = session.scalar(
            select(m.Deposit.id).where(
                or_(
                    m.Deposit.close_movement_id == movement_id,
                    m.Deposit.open_movement_id == movement_id,
                ),
                m.Deposit.id != row.id,
            )
        )
        linked = session.scalar(
            select(m.LoanPaymentLink.id).where(
                m.LoanPaymentLink.movement_id == movement_id,
                m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
            )
        ) or session.scalar(
            select(m.Movement.id).where(
                m.Movement.id == movement_id, m.Movement.id.in_(_linked_elsewhere())
            )
        )
        if taken is not None or linked is not None:
            raise WealthError("E_DEPOSIT_TAKEN", field="close_movement_id")
        row.close_movement_id = movement_id

    def delete(self, actor: Actor, deposit_id: int) -> None:
        """Undo the mark: the two movements count again as plain flows."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._deposit(session, deposit_id)
            account, opened = row.account_id, row.opened_on
            session.delete(row)
        self._invalidate(account, opened)

    @staticmethod
    def _deposit(session: Session, deposit_id: int) -> m.Deposit:
        row = session.get(m.Deposit, deposit_id)
        if row is None:
            raise WealthError("E_DEPOSIT_NOT_FOUND")
        return row

    def _invalidate(self, account_id: int, on: date) -> None:
        """The value of the account changes from the opening on (SPEC 5.9)."""
        SqlLedgerRepository(self._factory).invalidate_cache(frozenset({account_id}), on)

    # ------------------------------------------------------------------ interest

    def _analysis(self, year: int) -> _Analysis:
        """``_analyse``, kept until the next write. Always in a session of its own: one opened
        before a write would keep what it read then as if it were current."""

        def build() -> _Analysis:
            with self._factory() as session:
                return _analyse(session, year)

        return self._analyses.get(year, build)

    def interest(self, actor: Actor, year: int) -> dict[str, Any]:
        """The interest of the year: every movement counted in «Intereses de cuentas» (the net
        interest of the deposits included) by month and by account, and the deposits closed in
        the year with gross, withholding, net and annual return.

        The interest of an account is net only when a withholding is found in the movements or
        the user said so: `state` is «detected», «net», «gross» or «unknown» for each account,
        and every amount that is not known is None. What is `received` is what was entered less
        the withholdings charged apart."""
        require_viewer(actor)
        if not 1900 <= year <= 2200:
            raise WealthError("E_VALIDATION", field="year")
        start, end = date(year, 1, 1), date(year, 12, 31)
        found = self._analysis(year)
        with self._factory() as session:
            counted, earned = found.counted, found.earned
            taxed, apart = found.taxed, found.apart
            pct = deposit_withholding_pct(session)
            closed = _closed_deposits(session, start, end)
            answers = {
                i: a
                for i, a in session.execute(select(m.Account.id, m.Account.interest_withholding))
            }
            first = session.scalar(select(func.min(balance_date())))
        months = [Decimal(0)] * 12
        months_deposits = [Decimal(0)] * 12
        deposit_moves = {mv.id for _, mv, _on in closed}
        sums: dict[int, _AccountInterest] = {}
        with calc_context():
            for r in earned:
                if not start <= r.on <= end:
                    continue
                item = sums.setdefault(r.account_id, _AccountInterest())
                charge = apart.get(r.movement_id)
                received = r.value if charge is None else r.value - charge.amount
                months[r.on.month - 1] += received
                if r.movement_id in deposit_moves:
                    months_deposits[r.on.month - 1] += r.value
                    continue
                item.own = True
                item.received += received
                item.gross += r.value + taxed.get(r.movement_id, Decimal(0))
                item.withheld += taxed.get(r.movement_id, Decimal(0))
                item.withheld += Decimal(0) if charge is None else charge.amount
                item.detected |= charge is not None or r.movement_id in taxed
            deposits = []
            withheld = Decimal(0)
            values = {r.movement_id: r for r in earned}
            for d, mv, on in closed:
                f = _figures(d, mv)
                withheld += f.withholding
                row = values.get(mv.id)
                if row is not None:  # in the base currency, at the rate of the net interest
                    item = sums.setdefault(d.account_id, _AccountInterest())
                    tax = row.value * f.withholding / f.net if f.net else Decimal(0)
                    item.deposits += row.value
                    item.deposit_withheld += tax
                deposits.append(
                    {
                        "id": d.id,
                        "account_id": d.account_id,
                        "opened_on": d.opened_on,
                        "closed_on": on,
                        "currency": d.currency,
                        "principal": money(d.principal),
                        "gross": money(f.gross),
                        "withholding": money(f.withholding),
                        "net": money(f.net),
                        "days": f.days,
                        "annual_pct": money(f.annual_pct),
                    }
                )
            by_account = [
                _account_interest(a, x, answers.get(a, "unknown"))
                for a, x in sorted(sums.items(), key=lambda kv: -(kv[1].received + kv[1].deposits))
            ]
            total = sum(months, Decimal(0))
            gross_part = sum(
                (sums[x["account_id"]].received for x in by_account if x["state"] == "gross"),
                Decimal(0),
            )
            unknown = sum(1 for x in by_account if x["state"] == "unknown")
            net_part = any(x["state"] in ("net", "detected") or x["has_deposits"]
                           for x in by_account)  # fmt: skip
            gross_any = any(x["state"] == "gross" for x in by_account)
            kind = (
                "unknown" if unknown
                else "mixed" if gross_any and net_part
                else "gross" if gross_any
                else "net"
            )  # fmt: skip
            account_withheld = sum((x.withheld for x in sums.values()), Decimal(0))
        years = list(range(first.year if first else year, self._today().year + 1))
        return {
            "year": year,
            "years": sorted(set(years) | {year}, reverse=True),
            "months": [money(x) for x in months],
            "months_deposits": [money(x) for x in months_deposits],
            "by_account": by_account,
            "total": money(total),
            "kind": kind,
            "unknown_accounts": unknown,
            "net_total": money(total - gross_part),
            "gross_total": money(gross_part),
            "deposits": deposits,
            "deposits_in_total": len(deposit_moves),
            "withheld": money(withheld),
            "account_withheld": money(account_withheld),
            "withheld_total": money(withheld + account_withheld),
            "base": counted.base,
            "withholding_pct": None if pct is None else format(pct, "f"),
        }

    def interest_entries(self, actor: Actor, year: int) -> Mapping[str, Any]:
        """Every interest of the year on its own, with its withholding, where it comes from and
        the charges that can be chosen for it; and the deposits that matured. Read-only."""
        require_viewer(actor)
        if not 1900 <= year <= 2200:
            raise WealthError("E_VALIDATION", field="year")
        today = self._today()

        def build() -> Mapping[str, Any]:
            found: Mapping[str, Any] = read_only(self._interest_list(year, today))
            return found

        return self._lists.get((year, today), build)

    def cash_results(
        self, actor: Actor, account_id: int, since: date, until: date
    ) -> tuple[CashResult, ...]:
        """`cash_results`, kept until the next write."""
        require_viewer(actor)

        def build() -> tuple[CashResult, ...]:
            with self._factory() as session:
                return tuple(cash_results(session, account_id, since, until))

        return self._cash.get((account_id, since, until), build)

    def not_deposits(self, actor: Actor, charges: Sequence[tuple[int, date]]) -> set[int]:
        """Of these withdrawals `(id, date)`, the ones that cannot be a deposit (1.0.0rc7): in
        «Taxes» or under it, or taken as the withholding of an interest (chosen by hand or found
        by the matching of the interest screen). Read-only."""
        require_viewer(actor)
        if not charges:
            return set()
        ids = [i for i, _ in charges]
        taxes = select(m.Category.id).where(m.Category.system_key == TAXES_KEY)
        under = select(m.Category.id).where(
            or_(m.Category.id.in_(taxes), m.Category.parent_id.in_(taxes))
        )
        with self._factory() as session:
            found = set(
                session.scalars(
                    select(m.Movement.id).where(
                        m.Movement.id.in_(ids), m.Movement.category_id.in_(under)
                    )
                )
            )
            found.update(
                session.scalars(
                    select(m.InterestLink.charge_movement_id).where(
                        m.InterestLink.charge_movement_id.in_(ids)
                    )
                )
            )
        # an interest takes a charge up to a few days later: the one of January may be December's
        years = {on.year for _, on in charges} | {on.year - 1 for _, on in charges if on.month == 1}
        wanted = set(ids) - found
        # the newest ones: in a page that spans more, an older charge is still offered
        for year in sorted(years, reverse=True)[:YEARS_PER_PAGE]:
            if not wanted or not 1900 <= year <= 2200:
                continue
            found |= wanted & self.interest_checks(actor, year).charges
        return found

    def withholding_category(self, actor: Actor) -> int | None:
        """The category a withholding is offered (SPEC 16.2.2): «Taxes» while it has no
        subcategories, else its factory «Taxes» subcategory if active, else none: one of the
        others has to be chosen."""
        require_viewer(actor)
        with self._factory() as session:
            found = {
                key: i
                for i, key in session.execute(
                    select(m.Category.id, m.Category.system_key).where(
                        m.Category.system_key.in_((TAXES_KEY, TAXES_CHILD_KEY)),
                        m.Category.id.in_(sorted(assignable_category_ids(session))),
                    )
                )
            }
        return found.get(TAXES_KEY, found.get(TAXES_CHILD_KEY))

    def interest_checks(self, actor: Actor, year: int) -> InterestChecks:
        """What the other screens need of the withholdings of a year, without the list of each
        interest and the charges it could take, which is much slower. Kept until the next write;
        raises `CashflowDomainError` when an exchange rate is missing."""
        require_viewer(actor)
        if not 1900 <= year <= 2200:
            raise WealthError("E_VALIDATION", field="year")

        def build() -> InterestChecks:
            found = self._analysis(year)
            with self._factory() as session:
                return _interest_checks(session, found, year)

        return self._checks.get(year, build)

    def _interest_list(self, year: int, today: date) -> dict[str, Any]:
        start, end = date(year, 1, 1), date(year, 12, 31)
        found = self._analysis(year)
        with self._factory() as session:
            counted = found.counted
            answers = {
                i: a
                for i, a in session.execute(select(m.Account.id, m.Account.interest_withholding))
            }
            taxes_id = session.scalar(
                select(m.Category.id).where(m.Category.system_key == TAXES_KEY)
            )
            busy = _busy_charges(session)
            eligible = set(
                session.scalars(
                    select(m.Movement.id).where(
                        balance_date().between(
                            start - timedelta(days=PICK_DAYS), end + timedelta(days=PICK_DAYS)
                        ),
                        m.Movement.type.in_(CHARGE_TYPES),
                        m.Movement.instrument_id.is_(None),
                        m.Movement.amount < Decimal(0),
                    )
                )
            )
            closed = _closed_deposits(session, start, end)
            first = session.scalar(select(func.min(balance_date())))
            checks = _interest_checks(session, found, year)
        rows_by_id = {r.movement_id: r for r in counted.rows}
        pools = _ChargePools(counted.rows, eligible - busy)
        taken = {c for c in found.decided.values() if c is not None}
        entries = []
        with calc_context():
            for r in _own_interest(found, year):
                state = "detected" if r.account_id in checks.detected else answers.get(r.account_id)
                if r.value <= 0:  # a charge in «Account interest»: it lowers the interest
                    entries.append(
                        _charge_entry(r, state or "unknown", r.movement_id in checks.hints)
                    )
                    continue
                entries.append(
                    _entry_view(
                        r,
                        found,
                        rows_by_id,
                        pools.around(r.account_id, r.on),
                        taken,
                        state or "unknown",
                        r.movement_id in checks.matched,
                    )
                )
            deposits = [
                _deposit_entry(d, mv, on, found.rules) for d, mv, on in closed
            ]  # fmt: skip
        entries.sort(key=lambda e: (e["on"], e["id"]), reverse=True)
        years = list(range(first.year if first else year, today.year + 1))
        return {
            "year": year,
            "years": sorted(set(years) | {year}, reverse=True),
            "base": counted.base,
            "entries": entries,
            "gaps": checks.gaps,
            "deposits": deposits,
            "taxes_category_id": taxes_id,
            "country": found.rules.country,
        }

    def set_charge(self, actor: Actor, interest_id: int, charge_id: int | None) -> None:
        """The user's choice for one interest: this charge is its withholding, or none is."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            interest = self._interest_movement(session, interest_id)
            if charge_id is not None:
                self._check_charge(session, interest, charge_id)
            row = session.scalar(
                select(m.InterestLink).where(m.InterestLink.interest_movement_id == interest_id)
            )
            if row is None:
                session.add(
                    m.InterestLink(
                        interest_movement_id=interest_id,
                        charge_movement_id=charge_id,
                        created_by=f"{actor.kind}:{actor.id or ''}",
                    )
                )
            else:
                row.charge_movement_id = charge_id

    def reset_charge(self, actor: Actor, interest_id: int) -> None:
        """Forget the choice: the automatic matching decides again."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = session.scalar(
                select(m.InterestLink).where(m.InterestLink.interest_movement_id == interest_id)
            )
            if row is not None:
                session.delete(row)

    @staticmethod
    def _interest_movement(session: Session, movement_id: int) -> m.Movement:
        found = session.scalar(
            select(m.Movement).where(
                m.Movement.id == movement_id,
                m.Movement.category_id.in_(_interest_categories()),
                m.Movement.instrument_id.is_(None),
                m.Movement.amount > Decimal(0),
                m.Movement.id.not_in(_taken_closes()),
                or_(m.Movement.tax.is_(None), m.Movement.tax == Decimal(0)),
                categorizable_condition(),
            )
        )
        if found is None:
            raise WealthError("E_INTEREST_NOT_FOUND")
        return found

    @staticmethod
    def _check_charge(session: Session, interest: m.Movement, charge_id: int) -> None:
        margin = timedelta(days=PICK_DAYS)
        charge = session.scalar(
            select(m.Movement).where(m.Movement.id == charge_id, categorizable_condition())
        )
        if (
            charge is None
            or charge.account_id != interest.account_id
            or charge.currency != interest.currency
            or charge.type not in CHARGE_TYPES
            or not -interest.amount <= charge.amount < 0
            or not interest.trade_date - margin <= charge.trade_date <= interest.trade_date + margin
            or charge_id in _busy_charges(session)
        ):
            raise WealthError("E_INTEREST_CHARGE", field="charge_id")
        taken = session.scalar(
            select(m.InterestLink.id).where(
                m.InterestLink.charge_movement_id == charge_id,
                m.InterestLink.interest_movement_id != interest.id,
            )
        )
        if taken is not None:
            raise WealthError("E_INTEREST_CHARGE_TAKEN", field="charge_id")

    def headline(self, actor: Actor) -> dict[str, Any] | None:
        """The interest of this month and this year, accounts and deposits apart, for the
        Summary page (0.1.0.dev14), with what is known of its withholding; None when nothing
        was earned this year."""
        today = self._today()
        data = self.interest(actor, today.year)
        if Decimal(data["total"]) == 0:
            return None
        with calc_context():
            year_deposits = sum((Decimal(x) for x in data["months_deposits"]), Decimal(0))
            month = Decimal(data["months"][today.month - 1])
            month_deposits = Decimal(data["months_deposits"][today.month - 1])
            year = Decimal(data["total"])
            return {
                "year": today.year,
                "base": data["base"],
                "month": money(month),
                "month_accounts": money(month - month_deposits),
                "month_deposits": money(month_deposits),
                "total": money(year),
                "accounts": money(year - year_deposits),
                "deposits": money(year_deposits),
                "kind": data["kind"],
                "unknown_accounts": data["unknown_accounts"],
                "net_total": data["net_total"],
                "gross_total": data["gross_total"],
            }

    def export_interest(
        self,
        actor: Actor,
        year: int,
        fmt: Literal["csv", "xlsx", "ods"],
        *,
        locale: str = "es",
        account_names: dict[int, str] | None = None,
    ) -> tuple[bytes, str]:
        """(content, media type) of the interest of the year. Text cells are protected against
        formula injection by `export_table`. Audited with the year only."""
        if fmt not in ("csv", "xlsx", "ods"):
            raise WealthError("E_REPORT_EXPORT")
        data = self.interest(actor, year)
        names = account_names or {}
        en = locale == "en"
        header = (
            ["Section", "Month", "Account", "Opened", "Closed", "Principal", "Gross", "Withholding",
             "Net", "Net annual %", "Received", "Withholding state"]
            if en
            else ["Sección", "Mes", "Cuenta", "Apertura", "Vencimiento", "Principal", "Bruto",
                  "Retención", "Neto", "Rentabilidad anual neta %", "Cobrado",
                  "Estado de la retención"]
        )  # fmt: skip
        month_label, deposit_label = ("Interest by month", "Deposit") if en else (
            "Intereses por mes", "Depósito")  # fmt: skip
        account_label = "Interest by account" if en else "Intereses por cuenta"
        states = (
            {"detected": "Withholding found in the movements", "net": "Arrives net",
             "gross": "Arrives gross", "unknown": "Not known"}
            if en
            else {"detected": "Retención localizada en los movimientos", "net": "Llega neto",
                  "gross": "Llega en bruto", "unknown": "No se sabe"}
        )  # fmt: skip
        rows: builtins.list[builtins.list[str | Decimal | date | None]] = [
            [month_label, f"{year}-{i + 1:02d}", None, None, None, None, None, None,
             _dec(v) if data["kind"] == "net" else None, None, _dec(v), None]
            for i, v in enumerate(data["months"])
        ]  # fmt: skip
        rows.extend(
            [account_label, None, names.get(x["account_id"], str(x["account_id"])), None, None,
             None, _dec(x["gross"]), _dec(x["withholding"]), _dec(x["net"]), None,
             _dec(x["received"]), states[x["state"]]]
            for x in data["by_account"]
        )  # fmt: skip
        rows.extend(
            [deposit_label, None, names.get(x["account_id"], str(x["account_id"])),
             x["opened_on"], x["closed_on"], _dec(x["principal"]),
             _dec(x["gross"]), _dec(x["withholding"]), _dec(x["net"]), _dec(x["annual_pct"]),
             _dec(x["net"]), None]
            for x in data["deposits"]
        )  # fmt: skip
        content, media = export_table("interest", ReportTable(header, rows), fmt, locale=locale)
        with self._factory.begin() as session:
            write_audit(
                session.connection(),
                AuditAction.INTEREST_EXPORT,
                object_type="interest",
                detail={"year": year, "format": fmt},
                actor=actor,
            )
        return content, media


@dataclass
class _AccountInterest:
    """The sums of one account in one year, in the base currency. `own` is the interest of the
    account itself; the deposits, which arrive net, are kept apart."""

    own: bool = False
    detected: bool = False
    received: Decimal = Decimal(0)
    gross: Decimal = Decimal(0)
    withheld: Decimal = Decimal(0)
    deposits: Decimal = Decimal(0)
    deposit_withheld: Decimal = Decimal(0)


def _account_interest(account_id: int, x: _AccountInterest, answer: str) -> dict[str, Any]:
    state = "detected" if x.detected else answer if x.own else "net"
    received = x.received + x.deposits
    gross: Decimal | None = x.gross + x.deposits + x.deposit_withheld
    withholding: Decimal | None = x.withheld + x.deposit_withheld
    net: Decimal | None = received
    if x.own and state == "net":  # taken off inside the bank: how much is not known
        gross = withholding = None
    elif x.own and state == "gross":
        net = None
    elif x.own and state == "unknown":
        gross = withholding = net = None
    return {
        "account_id": account_id,
        "state": state,
        "answerable": x.own and not x.detected,
        "has_deposits": x.deposits != 0,
        "received": money(received),
        "gross": money(gross),
        "withholding": money(withholding),
        "net": money(net),
    }


@dataclass(frozen=True)
class _Analysis:
    """The interest movements around one year and what is known of their withholding."""

    counted: Counted
    earned: list[CountedRow]
    closing: set[int]  # the entries that close a deposit
    taxed: dict[int, Decimal]  # tax carried by the movement itself
    apart: dict[int, MoneyEntry]  # the charge of each interest, by hand or matched
    decided: dict[int, int | None]  # the user's choices
    expected: dict[int, Decimal]  # the usual withholding, where a rule applies
    exact: dict[int, Decimal]  # the same, not rounded
    rules: Rules


def _interest_categories() -> Select[int]:
    """«Account interest» and its subcategories: with them, a movement can only be in one."""
    root = select(m.Category.id).where(m.Category.system_key == DEPOSIT_INTEREST_KEY)
    return select(m.Category.id).where(
        or_(m.Category.system_key == DEPOSIT_INTEREST_KEY, m.Category.parent_id.in_(root))
    )


def _analyse(session: Session, year: int) -> _Analysis:
    # A margin around the year: a charge can fall in the next one, and an interest of the end
    # of the previous one takes its own charge first.
    margin = timedelta(days=PICK_DAYS)
    since, until = date(year, 1, 1) - margin, date(year, 12, 31) + margin
    counted = load_counted(session, None, since=since, until=until)
    interest_ids = set(session.scalars(_interest_categories()))
    rules = load_rules(session)
    closing = set(session.scalars(_taken_closes()))
    deposit_gross = {
        mv.id: _figures(d, mv) for d, mv, _on in _closed_deposits(session, since, until)
    }
    embedded, chargeable, loose = _withholding_sources(session, since, until)
    decided = {
        i: c
        for i, c in session.execute(
            select(m.InterestLink.interest_movement_id, m.InterestLink.charge_movement_id)
        )
    }
    earned = [r for r in counted.rows if r.category_id in interest_ids and r.side == "income"]
    with calc_context():
        own = [r for r in earned if r.movement_id not in closing and r.value > 0]
        taxed = {
            r.movement_id: r.value * embedded[r.movement_id] / r.amount
            for r in own
            if r.movement_id in embedded
        }
        exact: dict[int, Decimal] = {}
        paid: dict[tuple[int, int], Decimal] = {}  # (institution, year): gross so far
        for r in earned:
            if r.value <= 0:
                continue
            gross = r.value + taxed.get(r.movement_id, Decimal(0))
            f = deposit_gross.get(r.movement_id)
            if f is not None and f.net:
                gross = r.value * f.gross / f.net
            institution = rules.accounts.get(r.account_id, (0, None))[0]
            prior = paid.get((institution, r.on.year), Decimal(0))
            paid[(institution, r.on.year)] = prior + gross
            schedule, _status = rules.schedule(r.account_id, "interest", r.on)
            if schedule is not None:
                exact[r.movement_id] = exact_tax(schedule, gross, prior)
        expected = {i: q(tax, 2) for i, tax in exact.items()}
        charges = {
            r.movement_id: MoneyEntry(
                r.movement_id,
                r.account_id,
                r.on,
                -r.amount_base,
                strong_only=r.movement_id in loose,
            )
            for r in counted.rows
            if r.amount_base < 0
        }
        open_ids = {r.movement_id for r in own} - set(taxed)
        apart = match_withholdings(
            [
                MoneyEntry(r.movement_id, r.account_id, r.on, r.value, expected.get(r.movement_id))
                for r in own
                if r.movement_id in open_ids
            ],
            [c for i, c in charges.items() if i in chargeable or i in loose],
            {i: charges.get(c or 0) for i, c in decided.items() if i in open_ids},
            frozenset(c for c in decided.values() if c is not None),
        )
    return _Analysis(counted, earned, closing, taxed, apart, decided, expected, exact, rules)


CashField = Literal["income", "taxes", "fees"]
InterestState = Literal["known", "net", "gross", "unknown"]
_FLOW_TYPES: Final = (MovementType.CONTRIBUTION, MovementType.WITHDRAWAL)


@dataclass(frozen=True)
class CashResult:
    """An amount of the «Interest and fees» table of a cash account that the engine leaves out
    because its movement is a contribution or a withdrawal (1.0.0rc7). In the base currency:
    interest > 0 is earned; a tax or a fee > 0 is a charge and < 0 a refund.

    `state` is set on the interest of the account itself (not on a deposit), as the interest
    screen sees it in its year: «known» when its withholding is found in the movements of that
    year (or there is none to find: an interest movement outside «Intereses de cuentas»), else
    the user's answer: «net», «gross» or «unknown». The interest of type interest is counted by
    the engine, so it comes here with `value` 0 and only its state."""

    on: date
    field: CashField
    value: Decimal
    state: InterestState | None = None


def cash_results(
    session: Session, account_id: int, since: date, until: date
) -> builtins.list[CashResult]:
    """What a cash account earned and paid in [since, until] that the engine does not count, by
    the criterion of the interest screen:

    - interest: the contributions and withdrawals in «Intereses de cuentas», plus the tax they
      carry (gross = entered + tax);
    - taxes: the charges taken as the withholding of an interest of the account (chosen by hand
      or matched, as in the interest screen), dated as their interest, plus that carried tax. Any
      other movement in the «taxes» category is not a cost of the account (it can be the income
      tax of the household paid from it);
    - fees: the contributions and withdrawals in «Comisiones bancarias» or under it (a refund
      lowers them).

    A charge of type tax or fee taken as a withholding is already counted by the engine, on its
    own date: it is taken off there and put in the taxes on the date of its interest.

    Left out, because the engine counts them or they are not results: the movements of type
    interest and dividend, and the other fees and taxes, the closing entry of a deposit (the
    engine has its gross and withholding), the parts of a movement linked to a loan payment,
    the internal categories and the transfers. Each movement counts once. Raises
    `CashflowDomainError` when an exchange rate is missing, like the interest screen."""
    interest_ids = set(session.scalars(_interest_categories()))
    fees_root = select(m.Category.id).where(m.Category.system_key == BANK_FEES_KEY)
    fee_ids = set(
        session.scalars(
            select(m.Category.id).where(
                or_(m.Category.id.in_(fees_root), m.Category.parent_id.in_(fees_root))
            )
        )
    )
    answer = session.scalar(
        select(m.Account.interest_withholding).where(m.Account.id == account_id)
    )
    flows = (
        m.Movement.account_id == account_id,
        m.Movement.type.in_(_FLOW_TYPES),
        m.Movement.instrument_id.is_(None),
    )
    years: builtins.list[int] = []
    if interest_ids:
        dates = session.scalars(
            select(balance_date()).where(
                m.Movement.account_id == account_id,
                m.Movement.instrument_id.is_(None),
                m.Movement.category_id.in_(interest_ids),
                balance_date().between(since, until),
            )
        )
        years = sorted({d.year for d in dates})
    out: builtins.list[CashResult] = []
    pending: builtins.list[tuple[date, MoneyEntry]] = []
    with calc_context():
        for year in years:
            found = _analyse(session, year)
            mine = {
                r.movement_id: r
                for r in found.earned
                if r.account_id == account_id
                and r.part == "whole"  # not the closing entry of a deposit
                and r.movement_id not in found.closing
                and r.on.year == year
            }
            in_flows = set(
                session.scalars(select(m.Movement.id).where(*flows, m.Movement.id.in_(list(mine))))
            )
            detected = any(
                r.value > 0 and (r.movement_id in found.taxed or r.movement_id in found.apart)
                for r in mine.values()
            )
            state: InterestState = "known" if detected else _answer_state(answer)
            for mid, r in mine.items():
                if not since <= r.on <= until:
                    continue
                if mid not in in_flows:  # of type interest: the engine has its amounts
                    out.append(CashResult(r.on, "income", Decimal(0), state))
                    continue
                tax = found.taxed.get(mid, Decimal(0))
                out.append(CashResult(r.on, "income", r.value + tax, state))
                if tax:
                    out.append(CashResult(r.on, "taxes", tax))
            for mid, charge in found.apart.items():
                paid = mine.get(mid)
                if (
                    paid is not None
                    and since <= paid.on <= until
                    and charge.account_id == account_id
                ):
                    pending.append((paid.on, charge))
        charge_ids = [c.id for _, c in pending]
        charge_types = {
            i: (kind, on)
            for i, kind, on in session.execute(
                select(m.Movement.id, m.Movement.type, balance_date()).where(
                    m.Movement.id.in_(charge_ids)
                )
            )
        }
        charged: set[int] = set()
        for on, charge in pending:
            if charge.id in charged:
                continue
            charged.add(charge.id)
            kind, charged_on = charge_types[charge.id]
            if kind in (MovementType.TAX, MovementType.FEE):
                # the engine has it, on its own date: moved to the taxes of its interest
                field: CashField = "taxes" if kind == MovementType.TAX else "fees"
                out.append(CashResult(charged_on, field, -charge.amount))
            out.append(CashResult(on, "taxes", charge.amount))
        if fee_ids:
            wanted = [
                i
                for i in session.scalars(
                    select(m.Movement.id).where(
                        *flows,
                        m.Movement.category_id.in_(fee_ids),
                        balance_date().between(since, until),
                    )
                )
                if i not in charged
            ]
            if wanted:
                for row in load_counted(session, None, ids=wanted).rows:
                    if row.part == "whole" and row.category_id in fee_ids:
                        out.append(CashResult(row.on, "fees", row.value))
    return out


def _answer_state(answer: str | None) -> InterestState:
    return "net" if answer == "net" else "gross" if answer == "gross" else "unknown"


@dataclass(frozen=True)
class CashPeriod:
    """One row of the «Interest and fees» table, signed as money moves (fees and taxes < 0).
    None is «not known», as in the interest screen: the gross and the taxes when some interest
    of the period arrives net or nobody knows; the net when some arrives gross (its tax is due
    later) or nobody knows."""

    income: Decimal | None
    fees: Decimal
    taxes: Decimal | None
    net: Decimal | None


def cash_period(
    engine_income: Decimal,
    engine_taxes: Decimal,
    engine_fees: Decimal,
    results: Sequence[CashResult],
    start: date,
    end: date,
) -> CashPeriod:
    """The engine's income, taxes and fees of [start, end] (`PerformanceSummary`) plus the
    results of `cash_results` in it. Nothing is rounded here."""
    with calc_context():
        income, taxes, fees = engine_income, engine_taxes, engine_fees
        states: set[str] = set()
        for r in results:
            if not start <= r.on <= end:
                continue
            if r.field == "income":
                income += r.value
                if r.state is not None:
                    states.add(r.state)
            elif r.field == "taxes":
                taxes += r.value
            else:
                fees += r.value
        gross_known = not states & {"net", "unknown"}
        net_known = not states & {"gross", "unknown"}
        return CashPeriod(
            income=income if gross_known else None,
            fees=-fees,
            taxes=-taxes if gross_known else None,
            net=income - taxes - fees if net_known else None,
        )


def _closed_deposits(
    session: Session, start: date, end: date
) -> list[tuple[m.Deposit, m.Movement, date]]:
    """The deposits closed in [start, end] with the closing entry and the date its interest
    counts on. Their days run between the movement dates, as `opened_on` was stored."""
    day = balance_date()
    return [
        (d, mv, on)
        for d, mv, on in session.execute(
            select(m.Deposit, m.Movement, day)
            .join(m.Movement, m.Movement.id == m.Deposit.close_movement_id)
            .where(
                day.between(start, end),
                m.Movement.type == MovementType.CONTRIBUTION,
            )
            .order_by(day, m.Deposit.id)
        )
    ]


def _figures(d: m.Deposit, closed: m.Movement) -> DepositFigures:
    return figures(d.principal, closed.amount, d.opened_on, closed.trade_date,
                   d.gross_interest, d.withholding_pct)  # fmt: skip


def _unusual(tax: Decimal | None, expected: Decimal | None, gross: Decimal | None) -> bool:
    if tax is None or expected is None or gross is None or gross <= 0:
        return False
    return not is_usual(tax, expected, gross)


def _percentage(tax: Decimal | None, gross: Decimal | None) -> str | None:
    if tax is None or gross is None or gross <= 0:
        return None
    return money(q(tax / gross * 100, 2))


def _busy_charges(session: Session) -> set[int]:
    """Movements something else already explains, which cannot be a withholding."""
    loans = select(m.LoanPaymentLink.movement_id).where(
        m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED
    )
    found = set(session.scalars(loans))
    found.update(session.scalars(_linked_elsewhere()))
    found.update(session.scalars(select(m.Deposit.open_movement_id)))
    return found


class _ChargePools:
    """The charges that may be offered, per account and ordered by date: each interest looks
    only at those within ``PICK_DAYS`` of it."""

    def __init__(self, rows: Sequence[CountedRow], eligible: set[int]) -> None:
        by_account: dict[int, builtins.list[tuple[int, CountedRow]]] = {}
        for position, row in enumerate(rows):
            if row.movement_id in eligible:
                by_account.setdefault(row.account_id, []).append((position, row))
        self._pools: dict[int, tuple[builtins.list[date], builtins.list[tuple[int, CountedRow]]]]
        self._pools = {}
        for account, pool in by_account.items():
            pool.sort(key=lambda x: x[1].on)
            self._pools[account] = ([row.on for _, row in pool], pool)

    def around(self, account_id: int, on: date) -> builtins.list[tuple[int, CountedRow]]:
        """``(position in the book, charge)``: the position breaks ties between charges."""
        dates, pool = self._pools.get(account_id, ([], []))
        margin = timedelta(days=PICK_DAYS)
        return pool[bisect_left(dates, on - margin) : bisect_right(dates, on + margin)]


def _entry_view(
    r: CountedRow,
    found: _Analysis,
    rows: dict[int, CountedRow],
    pool: list[tuple[int, CountedRow]],
    taken: set[int],
    answer: str,
    right: bool,
) -> dict[str, Any]:
    """One interest: gross, withholding and net as far as they are known."""
    iid = r.movement_id
    charge = found.apart.get(iid)
    carried = found.taxed.get(iid)
    gross: Decimal | None = r.value
    tax: Decimal | None = None
    net: Decimal | None = r.value
    if carried is not None:
        source, gross, tax = "carried", r.value + carried, carried
    elif charge is not None:
        source = "manual" if iid in found.decided else "auto"
        tax, net = charge.amount, r.value - charge.amount
    else:
        source = "removed" if iid in found.decided else "none"
        if answer == "net":
            gross = None
        elif answer == "gross":  # as «By account»: the tax is due later, the net is not known
            tax, net = Decimal(0), None
        elif answer == "detected":  # the account has its withholdings apart: none for this one
            tax = Decimal(0)
        else:
            gross = net = None
    expected = found.expected.get(iid)
    schedule, status = found.rules.schedule(r.account_id, "interest", r.on)
    mine = found.decided.get(iid)  # its own charge stays among the choices
    target = expected if expected is not None else Decimal(0)
    picks = heapq.nsmallest(
        PICKS_MAX,
        (
            (abs(-c.amount_base - target), abs((c.on - r.on).days), position, c)
            for position, c in (pool if carried is None else ())
            if c.currency == r.currency
            and -c.amount_base <= r.value
            and (c.movement_id == mine or c.movement_id not in taken)
        ),
    )

    def view(c: CountedRow) -> dict[str, Any]:
        party, concept = found.counted.texts.get(c.movement_id, (None, None))
        return {
            "id": c.movement_id,
            "on": c.on,
            "amount": money(-c.amount_base),
            "concept": concept or party or "",
            "uncategorized": c.category_id is None,
            "category_id": c.category_id,
        }

    matched = None if charge is None else rows.get(charge.id)
    return {
        "id": iid,
        "account_id": r.account_id,
        "on": r.on,
        "source": source,
        "answer": answer,
        "received": money(r.value),
        "gross": money(gross),
        "withholding": money(tax),
        "net": money(net),
        "pct": _percentage(tax, gross),
        "expected": money(expected),
        # what agrees, or the user chose, is not questioned
        "warning": source in ("carried", "auto") and not right and _unusual(tax, expected, gross),
        "no_rule": None if schedule is not None else status,
        "charge": None if matched is None else view(matched),
        "choices": [view(c) for *_, c in picks],
        "decided": iid in found.decided,
        "looks_withheld": False,
    }


@dataclass(frozen=True)
class InterestChecks:
    """The withholdings of the interest of one year, checked (1.0.0rc7). Read-only."""

    gaps: Sequence[Mapping[str, Any]]  # `_withholding_gaps`
    matched: frozenset[int]  # interests whose withholding agrees, alone or with its day
    hints: Mapping[int, int]  # `_withholding_hints`
    detected: frozenset[int]  # accounts with a withholding found in the year
    charges: frozenset[int]  # movements taken as the withholding of an interest


def _own_interest(found: _Analysis, year: int) -> list[CountedRow]:
    """The interest of the accounts in the year, without the closing entries of deposits."""
    return [r for r in found.earned if r.on.year == year and r.movement_id not in found.closing]


def _interest_checks(session: Session, found: _Analysis, year: int) -> InterestChecks:
    mine = _own_interest(found, year)
    # the same state as the row of the account in «By account»
    detected = {
        r.account_id for r in mine if r.movement_id in found.taxed or r.movement_id in found.apart
    }
    answers = {
        i: a for i, a in session.execute(select(m.Account.id, m.Account.interest_withholding))
    }
    pct = deposit_withholding_pct(session)
    with calc_context():
        hints = _withholding_hints(mine, found, pct)
        rows = {r.movement_id: r for r in found.counted.rows}
        gaps, matched = _withholding_gaps(mine, rows, found, detected, answers, hints)
    return InterestChecks(
        gaps=read_only(gaps),
        matched=frozenset(matched),
        hints=read_only(hints),
        detected=frozenset(detected),
        charges=frozenset(
            found.apart[r.movement_id].id for r in mine if r.movement_id in found.apart
        ),
    )


@dataclass(frozen=True)
class _Compared:
    """An interest with its usual withholding and the one found, in the base currency at the
    rate of the interest, so that the exchange rate of another day is never a difference."""

    row: CountedRow
    exact: Decimal
    located: Decimal
    rate: Decimal
    settled: bool
    charged: bool = False  # a charge apart was found for it

    @property
    def expected(self) -> Decimal:
        return self.located if self.settled else q(self.exact, 2)


def _compared(r: CountedRow, rows: Mapping[int, CountedRow], found: _Analysis) -> _Compared:
    iid = r.movement_id
    exact = found.exact[iid]
    rate = abs(r.value / r.amount) if r.amount else Decimal(1)
    if iid in found.taxed:  # written in the movement itself
        return _Compared(r, exact, found.taxed[iid], rate, True)
    charge = found.apart.get(iid)
    row = None if charge is None else rows.get(charge.id)
    if iid in found.decided:
        return _Compared(r, exact, Decimal(0) if charge is None else charge.amount, rate, True)
    located = Decimal(0) if charge is None else charge.amount
    if row is not None and row.currency == r.currency:
        located = -row.amount * rate
    return _Compared(r, exact, located, rate, agrees(located, exact, rate), charge is not None)


def _withholding_gaps(
    mine: Sequence[CountedRow],
    rows: Mapping[int, CountedRow],
    found: _Analysis,
    detected: Collection[int],
    answers: Mapping[int, str],
    hints: Mapping[int, int],
) -> tuple[list[dict[str, Any]], set[int]]:
    """The accounts whose withholdings do not add up to the usual ones (1.0.0rc7), with the
    interests that cause it. ``hints``: {charge: interest} of `_withholding_hints`.
    Also the interests looked at whose withholding agrees.

    Never in an account the user said arrives net or gross. In the others, all the interests
    when a withholding was found in the year («detected»); when none was, only those with a
    charge that looks like their withholding.

    An interest counts when it has a usual percentage, and is settled when the user chose its
    charge (or that it has none), when the movement itself carries the tax, or when they agree
    but for the rounding to cents. The interests of one day are also settled together when a
    single charge pays for all of them (each withholding may have been rounded before adding).
    A settled one adds the same to both sums, so the difference of the account is the sum of
    those listed."""
    charge_of = {interest: charge for charge, interest in hints.items()}
    accounts: dict[int, dict[date, list[_Compared]]] = {}
    for r in mine:
        if (
            r.value > 0
            and r.movement_id in found.exact
            and answers.get(r.account_id, "unknown") == "unknown"
            and (r.account_id in detected or r.movement_id in charge_of)
        ):
            days = accounts.setdefault(r.account_id, {})
            days.setdefault(r.on, []).append(_compared(r, rows, found))
    out = []
    matched: set[int] = set()
    for account_id, days in sorted(accounts.items()):
        listed: list[_Compared] = []
        expected = located = Decimal(0)
        for day in days.values():
            open_ = [x for x in day if not x.settled]
            if sum(x.charged for x in open_) == 1 < len(open_) and agrees(
                sum((x.located for x in open_), Decimal(0)),
                sum((x.exact for x in open_), Decimal(0)),
                len(open_) * max(Decimal(1), *(x.rate for x in open_)),
            ):
                day = [replace(x, settled=True) for x in day]
                open_ = []
            expected += sum((x.expected for x in day), Decimal(0))
            located += sum((x.located for x in day), Decimal(0))
            listed.extend(open_)
            matched.update(
                x.row.movement_id for x in day if x.settled and x.row.movement_id not in found.taxed
            )
        if not listed:
            continue
        listed.sort(key=lambda x: (x.row.on, x.row.movement_id), reverse=True)
        out.append(
            {
                "account_id": account_id,
                "expected": money(expected),
                "located": money(located),
                "difference": money(expected - located),
                "entries": [
                    {
                        "id": x.row.movement_id,
                        "on": x.row.on,
                        "received": money(x.row.value),
                        "expected": money(x.expected),
                        "located": money(x.located),
                        "difference": money(x.expected - x.located),
                        "elsewhere": charge_of.get(x.row.movement_id),  # the charge, if any
                    }
                    for x in listed
                ],
            }
        )
    return out, matched


def _withholding_hints(
    rows: Sequence[CountedRow], found: _Analysis, pct: Decimal | None
) -> dict[int, int]:
    """{charge in «Account interest»: the interest whose withholding it looks like} (1.0.0rc7):
    one of its account and day, still without a withholding and not answered by hand, whose
    usual withholding it is (the rule of the account, or else the percentage of the deposits in
    the settings). Only a hint: it is never matched by itself and, until the user moves it to
    «Taxes», it lowers the interest as any other charge in «Account interest» (an interest given
    back to the bank, for one)."""
    waiting: dict[tuple[int, date], list[tuple[CountedRow, Decimal]]] = {}
    for r in rows:
        iid = r.movement_id
        if r.value <= 0 or iid in found.apart or iid in found.taxed or iid in found.decided:
            continue
        expected = found.expected.get(iid)
        if expected is None and pct is not None and 0 < pct < 100:
            expected = r.value * pct / 100
        day = waiting.setdefault((r.account_id, r.on), [])
        if expected and len(day) < HINTS_PER_DAY:
            day.append((r, expected))
    hints: dict[int, int] = {}
    for charge in rows:
        if charge.value >= 0:
            continue
        for r, expected in waiting.get((charge.account_id, charge.on), ()):
            if is_usual(-charge.value, expected, r.value):
                hints[charge.movement_id] = r.movement_id
                break
    return hints


def _charge_entry(r: CountedRow, answer: str, looks_withheld: bool = False) -> dict[str, Any]:
    """A charge in «Account interest» that is not the withholding of an interest (1.0.0rc7): a
    row of its own, negative, so that the rows add up to the total of the year. When it looks
    like a withholding filed under the interest, the screen says so and offers to move it to
    «Taxes»; then the usual matching takes it."""
    return {
        "id": r.movement_id,
        "account_id": r.account_id,
        "on": r.on,
        "source": "charge",
        "answer": answer,
        "received": money(r.value),
        "gross": money(r.value),
        "withholding": None,
        "net": money(r.value),
        "pct": None,
        "expected": None,
        "warning": False,
        "no_rule": None,
        "charge": None,
        "choices": [],
        "decided": False,
        "looks_withheld": looks_withheld,
    }


def _deposit_entry(d: m.Deposit, mv: m.Movement, on: date, rules: Rules) -> dict[str, Any]:
    f = _figures(d, mv)
    known = d.gross_interest is not None or d.withholding_pct is not None
    schedule, _status = rules.schedule(d.account_id, "interest", on)
    expected = None if schedule is None else expected_tax(schedule, f.gross)
    return {
        "id": d.id,
        "account_id": d.account_id,
        "on": on,
        "currency": d.currency,
        "gross": money(f.gross),
        "withholding": money(f.withholding),
        "net": money(f.net),
        "pct": _percentage(f.withholding, f.gross),
        "warning": known and _unusual(f.withholding, expected, f.gross),
    }


def _withholding_sources(
    session: Session, since: date, until: date
) -> tuple[dict[int, Decimal], set[int], set[int]]:
    """({movement: tax it carries}, the charges marked as a tax, the plain withdrawals without
    a category). The marked ones are of type tax or of the «taxes» category or one under it; the
    others are only taken when their amount is the usual withholding. None has an instrument or
    is already explained by a loan payment, a planned item or a match."""
    period = balance_date().between(since, until)
    carried = session.execute(
        select(m.Movement.id, m.Movement.tax).where(
            period, m.Movement.tax.is_not(None), m.Movement.instrument_id.is_(None)
        )
    )
    embedded = {i: tax for i, tax in carried if tax is not None and tax > 0}
    taxes = select(m.Category.id).where(m.Category.system_key == TAXES_KEY)
    under = select(m.Category.id).where(
        or_(m.Category.id.in_(taxes), m.Category.parent_id.in_(taxes))
    )
    plain = (
        period,
        m.Movement.instrument_id.is_(None),
        m.Movement.amount < Decimal(0),
        m.Movement.id.not_in(
            select(m.LoanPaymentLink.movement_id).where(
                m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED
            )
        ),
        m.Movement.id.not_in(_linked_elsewhere()),
    )
    marked = or_(m.Movement.type == MovementType.TAX, m.Movement.category_id.in_(under))
    charges = session.scalars(select(m.Movement.id).where(*plain, marked))
    loose = session.scalars(
        select(m.Movement.id).where(
            *plain,
            m.Movement.type == MovementType.WITHDRAWAL,
            m.Movement.category_id.is_(None),
        )
    )
    return embedded, set(charges), set(loose)


def _dec(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


def _terms(d: m.Deposit) -> DepositTerms:
    return DepositTerms(
        d.id, d.account_id, d.currency, d.principal, d.opened_on, d.matures_on, d.rate_pct
    )


def _concept(x: m.Movement) -> str | None:
    return search_fold(x.description) or search_fold(x.counterparty) or None


def _movements(session: Session, ids: Sequence[int]) -> dict[int, m.Movement]:
    if not ids:
        return {}
    return {x.id: x for x in session.scalars(select(m.Movement).where(m.Movement.id.in_(ids)))}


def _movement_view(x: m.Movement) -> dict[str, Any]:
    return {
        "id": x.id,
        "account_id": x.account_id,
        "trade_date": x.trade_date,
        "amount": money(x.amount),
        "currency": x.currency,
        "description": x.description,
        "counterparty": x.counterparty,
    }


def _deposit_view(
    d: m.Deposit,
    opened: m.Movement | None,
    closed: m.Movement | None,
    rules: Rules,
    today: date,
    renewed_by: int | None,
) -> dict[str, Any]:
    status = "closed" if closed is not None else "matured" if d.matures_on <= today else "open"
    view: dict[str, Any] = {
        "id": d.id,
        "account_id": d.account_id,
        "currency": d.currency,
        "principal": money(d.principal),
        "opened_on": d.opened_on,
        "matures_on": d.matures_on,
        "rate_pct": None if d.rate_pct is None else format(d.rate_pct, "f"),
        "gross_interest": money(d.gross_interest),
        "withholding_pct": None if d.withholding_pct is None else format(d.withholding_pct, "f"),
        "status": status,
        "open_movement": None if opened is None else _movement_view(opened),
        "close_movement": None if closed is None else _movement_view(closed),
        "renewed_from_id": d.renewed_from_id,
        "renewed_by_id": renewed_by,
        "proposal": None,
        "figures": None,
    }
    if closed is not None:
        entry = _deposit_entry(d, closed, closed.trade_date, rules)
        f = _figures(d, closed)
        view["figures"] = {
            "net": entry["net"],
            "withholding": entry["withholding"],
            "gross": entry["gross"],
            "days": f.days,
            "annual_pct": money(f.annual_pct),
            "unusual": entry["warning"],
        }
    return view
