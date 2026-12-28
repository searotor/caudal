"""The fees and expenses of a loan: the list, their movements and what the loan costs (SPEC
16.3.13).

An expense was paid with a charge apart or taken out of a disbursement. The movements of the first
kind are only a relation: they count where they counted. One of the second kind counts through the
link of its disbursement, so each change recomputes the links of the loan. Neither changes the
debt or the schedule.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.cashflow.counted import counted_condition
from app.core.calc.loan_links import (
    LOAN_EVENT_LINK_MAX,
    LOAN_EVENT_MANUAL_DAYS,
    PAYMENT_DIFFERS,
    EventLinkResult,
    LoanDue,
    eligible_by_hand,
    find_cost_links,
)
from app.core.calc.loans import Schedule
from app.core.roles import require_admin, require_viewer
from app.core.textcheck import PlainText
from app.core.types import Actor, MovementType
from app.db import models as m
from app.db.audit import acting_as
from app.db.clock import local_today_factory
from app.forecast.present import money
from app.wealth.common import check_cents, loan_schedule, movement_rows, plus_years
from app.wealth.errors import WealthError
from app.wealth.links import (
    CHOICES_MAX,
    excluded_movements,
    movement_view,
    movements_by_id,
    rows_near,
)
from app.wealth.loans import MIN_DAY, relink, schedule_dues, total_interest
from app.wealth.splits import withheld_amounts

LOAN_COSTS_MAX: Final = 100
ZERO: Final = Decimal(0)


class CostInput(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)

    kind: Literal[
        "opening_fee", "appraisal", "notary", "registry", "agency", "taxes", "broker", "other"
    ]
    detail: PlainText | None = Field(default=None, min_length=1, max_length=120)
    on_date: date
    amount: Decimal = Field(gt=0, lt=Decimal("1e15"), max_digits=19, decimal_places=4)
    # the disbursement it was taken out of (0: the initial one); None: a charge apart
    withheld_from: int | None = Field(default=None, ge=0, le=2**62)


@dataclass(frozen=True)
class CostPart:
    """A line of what a loan costs, up to today and from then on."""

    until_today: Decimal
    expected: Decimal

    def view(self) -> dict[str, Any]:
        return {
            "until_today": money(self.until_today),
            "expected": money(self.expected),
            "total": money(self.until_today + self.expected),
        }


def loan_cost(
    schedule: Schedule, expenses: Iterable[tuple[date, Decimal]], today: date
) -> dict[str, CostPart]:
    """What a loan costs (SPEC 16.3.13): the interest of its schedule, the fees of its early
    repayments and its `expenses` (date, amount). What was taken out of a disbursement is one of
    the expenses, with what its linked entries really lack: nothing is there twice."""
    listed = list(expenses)
    interest = total_interest(schedule, today)
    fees = sum((e.fee for e in schedule.events if e.on <= today), ZERO)
    paid = sum((amount for on, amount in listed if on <= today), ZERO)
    parts = {
        "interest": CostPart(interest, total_interest(schedule) - interest),
        "prepayment_fees": CostPart(fees, sum((e.fee for e in schedule.events), ZERO) - fees),
        "expenses": CostPart(paid, sum((amount for _on, amount in listed), ZERO) - paid),
    }
    parts["total"] = CostPart(
        sum((x.until_today for x in parts.values()), ZERO),
        sum((x.expected for x in parts.values()), ZERO),
    )
    return parts


def cost_loans(session: Session, movement_ids: Collection[int]) -> dict[int, int]:
    """movement -> the loan it pays an expense of, for the label in the list of movements."""
    rows = session.execute(
        select(m.LoanCostMovement.movement_id, m.LoanCost.loan_id)
        .join(m.LoanCost, m.LoanCost.id == m.LoanCostMovement.cost_id)
        .where(m.LoanCostMovement.movement_id.in_(movement_ids))
    )
    return {movement: loan for movement, loan in rows}


class LoanCostsService:
    def __init__(
        self, factory: sessionmaker[Session], *, today: Callable[[], date] | None = None
    ) -> None:
        self._factory = factory
        self._today = today or local_today_factory(factory)

    # ------------------------------------------------------------------ reads

    @staticmethod
    def _loan(session: Session, loan_id: int) -> m.Loan:
        row = session.get(m.Loan, loan_id)
        if row is None:
            raise WealthError("E_LOAN_NOT_FOUND")
        return row

    @staticmethod
    def _cost(session: Session, loan_id: int, cost_id: int) -> m.LoanCost:
        row = session.get(m.LoanCost, cost_id)
        if row is None or row.loan_id != loan_id:
            raise WealthError("E_LOAN_COST_NOT_FOUND")
        return row

    def _dues(self, session: Session, loan: m.Loan) -> dict[int, LoanDue]:
        """The disbursements of the loan, by id of the event (0: the initial one)."""
        withheld = withheld_amounts(session, [loan.id]).get(loan.id)
        schedule = loan_schedule(session, loan, self._today())
        dues = schedule_dues(schedule, loan.charge_account_id, withheld)
        return {seq: d for (kind, seq), d in dues.items() if kind == "disbursement"}

    @staticmethod
    def _search(session: Session, loan_id: int) -> EventLinkResult:
        """The charges that may be those of the expenses of a loan. The expenses of every loan
        take part, so that a charge that may be of another one is not proposed."""
        rows = session.execute(
            select(m.LoanCost, m.Loan)
            .join(m.Loan, m.Loan.id == m.LoanCost.loan_id)
            .where(
                m.LoanCost.paid == m.LoanCostPaid.CHARGED,
                m.Loan.charge_account_id.is_not(None),
                m.LoanCost.id.not_in(select(m.LoanCostMovement.cost_id)),
            )
            .order_by(m.LoanCost.id)
        )
        dues = [_due(cost, loan) for cost, loan in rows]
        wanted = [d for d in dues if d.loan_id == loan_id]
        if not wanted:
            return EventLinkResult((), (), False)
        charges = rows_near(session, wanted, [MovementType.WITHDRAWAL])
        if charges is None:
            return EventLinkResult((), (), True)
        taken = _taken(session, [r.id for r in charges])
        return find_cost_links(dues, charges, linked_movements=taken)

    @staticmethod
    def _movement_ids(session: Session, cost_ids: Collection[int]) -> dict[int, list[int]]:
        out: dict[int, list[int]] = {}
        for cost_id, movement_id in session.execute(
            select(m.LoanCostMovement.cost_id, m.LoanCostMovement.movement_id)
            .where(m.LoanCostMovement.cost_id.in_(cost_ids))
            .order_by(m.LoanCostMovement.movement_id)
        ):
            out.setdefault(cost_id, []).append(movement_id)
        return out

    def costs(self, actor: Actor, loan_id: int) -> dict[str, Any]:
        """The expenses of a loan with their movements, or what is proposed for them, and what the
        loan costs."""
        require_viewer(actor)
        today = self._today()
        with self._factory() as session:
            loan = self._loan(session, loan_id)
            stored = session.scalars(
                select(m.LoanCost)
                .where(m.LoanCost.loan_id == loan_id)
                .order_by(m.LoanCost.on_date, m.LoanCost.id)
            ).all()
            dues = self._dues(session, loan)
            found = self._search(session, loan_id)
            proposed = {p.due.seq: p.movement_ids for p in found.proposals}
            doubtful = {a.due.seq for a in found.ambiguous}
            linked = self._movement_ids(session, [x.id for x in stored])
            shown = [i for ids in [*linked.values(), *proposed.values()] for i in ids]
            movements = movements_by_id(session, shown)
            counted = set(
                session.scalars(
                    select(m.Movement.id).where(m.Movement.id.in_(shown), counted_condition())
                )
            )
            kept = _kept(session, loan_id)
            uncounted = dict(kept)  # of each linked disbursement
            rows = []
            expenses = []
            for cost in stored:
                ids = linked.get(cost.id, [])
                row = {**_view(cost), "state": "free", "movements": []}
                on, amount = cost.on_date, cost.amount
                if cost.paid is m.LoanCostPaid.WITHHELD:
                    row.update(state="withheld", disbursement=_withheld(cost, dues, kept))
                    seq = cost.disbursement_id or 0
                    if seq in uncounted:
                        amount = min(amount, uncounted[seq])
                        uncounted[seq] -= amount
                elif ids:
                    paid = _paid(loan, [movements[i] for i in ids])
                    row.update(state="linked", paid=money(paid))
                    if abs(paid - cost.amount) > PAYMENT_DIFFERS:
                        row["difference"] = money(paid - cost.amount)
                    # paid before its date, it is no longer to come
                    on, amount = min([on, *(movements[i].trade_date for i in ids)]), paid
                elif cost.id in proposed:
                    ids = list(proposed[cost.id])
                    row["state"] = "proposed"
                elif cost.id in doubtful:
                    row["state"] = "ambiguous"
                row["movements"] = [
                    {**movement_view(x), "counts": x.id in counted}
                    for x in sorted((movements[i] for i in ids), key=lambda x: (x.trade_date, x.id))
                ]
                rows.append(row)
                expenses.append((on, amount))
            schedule = loan_schedule(session, loan, today)
            return {
                "loan_id": loan_id,
                "currency": loan.currency,
                "costs": rows,
                "disbursements": _choices(dues),
                "max": LOAN_COSTS_MAX,
                "total": {
                    name: part.view() for name, part in loan_cost(schedule, expenses, today).items()
                },
                "warnings": ["W_LOAN_LINK_TRUNCATED"] if found.truncated else [],
            }

    def form(
        self,
        actor: Actor,
        loan_id: int,
        *,
        cost_id: int | None = None,
        withheld_from: int | None = None,
    ) -> dict[str, Any]:
        """What the page of an expense needs: a stored one, or a new one with what is still to be
        explained of a disbursement."""
        require_admin(actor)
        with self._factory() as session:
            loan = self._loan(session, loan_id)
            dues = self._dues(session, loan)
            values: dict[str, Any] = {}
            if cost_id is not None:
                values = _view(self._cost(session, loan_id, cost_id))
            elif withheld_from is not None:
                due = dues.get(withheld_from)
                if due is None:
                    raise WealthError("E_LOAN_LINK_STALE")
                arrived = _arrived(session, loan_id, withheld_from)
                missing = ZERO if arrived is None else due.expected - arrived
                values = {
                    "on_date": due.due,
                    "withheld_from": withheld_from,
                    "amount": money(missing) if missing > PAYMENT_DIFFERS else None,
                }
            return {
                "loan_id": loan_id,
                "loan_name": loan.name,
                "currency": loan.currency,
                "cost": values,
                "disbursements": _choices(dues),
            }

    def choices(self, actor: Actor, loan_id: int, cost_id: int) -> dict[str, Any]:
        """The movements that can be those of an expense, to choose them by hand."""
        require_admin(actor)
        with self._factory() as session:
            loan = self._loan(session, loan_id)
            cost = self._charged(session, loan_id, cost_id)
            due = _due(cost, loan)
            found = self._search(session, loan_id)
            current = set(self._movement_ids(session, [cost_id]).get(cost_id, ()))
            margin = timedelta(days=LOAN_EVENT_MANUAL_DAYS)
            near = [
                r
                for r in movement_rows(
                    session,
                    m.Movement.type.in_([MovementType.WITHDRAWAL, MovementType.CONTRIBUTION]),
                    m.Movement.currency == due.currency,
                    m.Movement.instrument_id.is_(None),
                    m.Movement.trade_date.between(due.due - margin, due.due + margin),
                )
                if eligible_by_hand(due, r)
            ]
            taken = _taken(session, [r.id for r in near])
            free = [r for r in near if r.id not in taken or r.id in current]
            free.sort(key=lambda r: (r.id not in current, abs((r.trade_date - due.due).days), r.id))
            options = [p for p in found.proposals if p.due.key == due.key]
            options += [o for a in found.ambiguous if a.due.key == due.key for o in a.options]
            shown = [r.id for r in free[:CHOICES_MAX]]
            movements = movements_by_id(
                session, [*shown, *(i for o in options for i in o.movement_ids)]
            )
            return {
                "loan_id": loan_id,
                "loan_name": loan.name,
                "currency": loan.currency,
                "cost": _view(cost),
                "expected": money(cost.amount),
                "max": LOAN_EVENT_LINK_MAX,
                "options": [
                    {
                        "movement_ids": list(o.movement_ids),
                        "movements": [movement_view(movements[i]) for i in o.movement_ids],
                    }
                    for o in options
                ],
                "movements": [
                    {**movement_view(movements[i]), "chosen": i in current}
                    for i in sorted(shown, key=lambda i: (movements[i].trade_date, i))
                ],
                "truncated": len(free) > CHOICES_MAX,
            }

    # ------------------------------------------------------------------ writes

    def set_cost(
        self, actor: Actor, loan_id: int, data: CostInput, *, cost_id: int | None = None
    ) -> int:
        require_admin(actor)
        check_cents(data.amount, "E_LOAN_AMOUNT_SCALE")
        if data.kind == "other" and data.detail is None:
            raise WealthError("E_LOAN_COST_DETAIL", field="detail")
        if not MIN_DAY <= data.on_date <= plus_years(self._today(), 50):
            raise WealthError("E_DATE_RANGE", field="on_date")
        with acting_as(actor), self._factory.begin() as session:
            loan = self._loan(session, loan_id)
            origin = data.withheld_from
            if origin is not None and origin not in self._dues(session, loan):
                raise WealthError("E_LOAN_LINK_STALE", field="withheld_from")
            if cost_id is None:
                total = session.scalar(
                    select(func.count())
                    .select_from(m.LoanCost)
                    .where(m.LoanCost.loan_id == loan_id)
                )
                if (total or 0) >= LOAN_COSTS_MAX:
                    raise WealthError("E_LOAN_COST_LIMIT")
                row = m.LoanCost(loan_id=loan_id)
                session.add(row)
            else:
                row = self._cost(session, loan_id, cost_id)
                if origin is not None and self._movement_ids(session, [cost_id]):
                    raise WealthError("E_LOAN_COST_HAS_MOVEMENTS")
            row.kind, row.detail = m.LoanCostKind(data.kind), data.detail
            row.on_date, row.amount = data.on_date, data.amount
            row.paid = m.LoanCostPaid.CHARGED if origin is None else m.LoanCostPaid.WITHHELD
            row.disbursement_id = origin or None
            self._relink(session, loan)
            return row.id

    def delete(self, actor: Actor, loan_id: int, cost_id: int) -> None:
        """Its movements stay, without the relation."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            loan = self._loan(session, loan_id)
            session.delete(self._cost(session, loan_id, cost_id))
            self._relink(session, loan)

    def link(self, actor: Actor, loan_id: int, cost_id: int, movement_ids: Sequence[int]) -> None:
        """Relate an expense to these movements and no others, or change nothing."""
        require_admin(actor)
        wanted = set(movement_ids)
        if not 1 <= len(movement_ids) <= LOAN_EVENT_LINK_MAX or len(wanted) != len(movement_ids):
            raise WealthError("E_VALIDATION", field="movement_ids")
        with acting_as(actor), self._factory.begin() as session:
            due = _due(self._charged(session, loan_id, cost_id), self._loan(session, loan_id))
            rows = movement_rows(session, m.Movement.id.in_(wanted))
            if len(rows) != len(wanted):
                raise WealthError("E_LOAN_LINK_STALE")
            current = set(self._movement_ids(session, [cost_id]).get(cost_id, ()))
            if _taken(session, sorted(wanted - current)) or not all(
                eligible_by_hand(due, r) for r in rows if r.id not in current
            ):
                raise WealthError("E_LOAN_LINK_NOT_ELIGIBLE")
            self._release(session, current - wanted)
            session.add_all(
                m.LoanCostMovement(movement_id=i, cost_id=cost_id) for i in sorted(wanted - current)
            )

    def unlink(self, actor: Actor, loan_id: int, cost_id: int) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            self._cost(session, loan_id, cost_id)
            current = self._movement_ids(session, [cost_id]).get(cost_id)
            if not current:
                raise WealthError("E_LOAN_LINK_NOT_FOUND")
            self._release(session, current)

    def use_paid(self, actor: Actor, loan_id: int, cost_id: int) -> None:
        """Write what its movements add up to as the amount of an expense."""
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            loan = self._loan(session, loan_id)
            row = self._charged(session, loan_id, cost_id)
            ids = self._movement_ids(session, [cost_id]).get(cost_id, [])
            paid = _paid(loan, movements_by_id(session, ids).values())
            if paid <= 0:
                raise WealthError("E_LOAN_LINK_STALE")
            check_cents(paid, "E_LOAN_AMOUNT_SCALE")
            row.amount = paid

    def _charged(self, session: Session, loan_id: int, cost_id: int) -> m.LoanCost:
        """An expense that can have movements of its own."""
        row = self._cost(session, loan_id, cost_id)
        if row.paid is not m.LoanCostPaid.CHARGED:
            raise WealthError("E_LOAN_LINK_STALE")
        return row

    @staticmethod
    def _release(session: Session, movement_ids: Collection[int]) -> None:
        for row in session.scalars(
            select(m.LoanCostMovement).where(m.LoanCostMovement.movement_id.in_(movement_ids))
        ):
            session.delete(row)

    def _relink(self, session: Session, loan: m.Loan) -> None:
        """What was taken out of the disbursements has changed: their links count it again."""
        session.flush()
        relink(session, loan, loan_schedule(session, loan, self._today()))


def _due(cost: m.LoanCost, loan: m.Loan) -> LoanDue:
    return LoanDue(
        loan.id, "cost", cost.id, cost.on_date, cost.amount, cost.amount, ZERO,
        loan.charge_account_id, loan.currency,
    )  # fmt: skip


def _taken(session: Session, ids: Sequence[int]) -> set[int]:
    """Those that already are something else. The category does not matter, and neither does a
    planned item: the relation changes no figure."""
    return excluded_movements(session, ids, manual_income=False, planned=False)


def _view(cost: m.LoanCost) -> dict[str, Any]:
    withheld = cost.paid is m.LoanCostPaid.WITHHELD
    return {
        "id": cost.id,
        "kind": cost.kind.value,
        "detail": cost.detail,
        "on_date": cost.on_date,
        "amount": money(cost.amount),
        "withheld_from": (cost.disbursement_id or 0) if withheld else None,
    }


def _choices(dues: Mapping[int, LoanDue]) -> list[dict[str, Any]]:
    """The disbursements an expense may have been taken out of."""
    return [
        {"seq": d.seq, "on_date": d.due, "amount": money(d.principal)}
        for d in sorted(dues.values(), key=lambda d: (d.due, d.seq))
    ]


def _paid(loan: m.Loan, movements: Iterable[m.Movement]) -> Decimal:
    """Charges less refunds, in the currency of the loan."""
    return -sum((x.amount for x in movements if x.currency == loan.currency), ZERO)


def _arrived(session: Session, loan_id: int, seq: int) -> Decimal | None:
    """What the entries linked to a disbursement add up to; None without any."""
    found = session.scalars(
        select(m.Movement.amount)
        .join(m.LoanPaymentLink, m.LoanPaymentLink.movement_id == m.Movement.id)
        .where(
            m.LoanPaymentLink.loan_id == loan_id,
            m.LoanPaymentLink.kind == m.LoanDueKind.DISBURSEMENT,
            m.LoanPaymentLink.seq == seq,
            m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
        )
    ).all()
    return sum(found, ZERO) if found else None


def _kept(session: Session, loan_id: int) -> dict[int, Decimal]:
    """What counts as an expense in the links of each linked disbursement."""
    out: dict[int, Decimal] = {}
    for seq, fee in session.execute(
        select(m.LoanPaymentLink.seq, m.LoanPaymentLink.fee).where(
            m.LoanPaymentLink.loan_id == loan_id,
            m.LoanPaymentLink.kind == m.LoanDueKind.DISBURSEMENT,
            m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
        )
    ):
        out[seq] = out.get(seq, ZERO) + (fee or ZERO)
    return out


def _withheld(
    cost: m.LoanCost, dues: Mapping[int, LoanDue], kept: Mapping[int, Decimal]
) -> dict[str, Any]:
    """The disbursement of an expense, and whether it counts: not linked, it does not; and never
    more than what the entries lack."""
    seq = cost.disbursement_id or 0
    due = dues[seq]
    partly = seq in kept and due.fee - kept[seq] > PAYMENT_DIFFERS
    return {
        "seq": seq,
        "on_date": due.due,
        "amount": money(due.principal),
        "linked": seq in kept,
        "counted": money(kept[seq]) if partly else None,
    }
