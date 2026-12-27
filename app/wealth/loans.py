"""Loans: conditions, rates, events, schedule, export (SPEC 5.13, 8.4 quater).

The schedule is computed on the fly. Every write recomputes it and the split of the applied
payment links in the same transaction; a change that would leave a link without a due date it
covers is refused with `E_LOAN_LINK_CONFLICT` and nothing is written. The fees and expenses of a
loan are in `app.wealth.loan_costs`; here, only the opening fee of a new one.
"""

from __future__ import annotations

import builtins
from collections.abc import Callable, Mapping, Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.calc.cashflow import add_months
from app.core.calc.loan_links import (
    PAYMENT_DIFFERS,
    LoanDue,
    eligible_by_hand,
    loan_disbursements,
    loan_dues,
    split_event,
    split_payment,
)
from app.core.calc.loans import (
    GRACE_MAX,
    LOAN_ENTRIES_MAX,
    LOAN_LIMIT,
    AppliedEvent,
    Installment,
    InterestCharge,
    LoanEventRow,
    LoanTerms,
    RateEntry,
    Schedule,
    boundary_of,
    build_schedule,
    end_date,
    next_review,
    outstanding,
    review_limits,
    step_months,
)
from app.core.calc.model import LoanSplit, MovementRow
from app.core.roles import require_admin, require_viewer
from app.core.textcheck import PlainText
from app.core.types import Actor
from app.db import models as m
from app.db.audit import AuditAction, acting_as, write_audit
from app.db.clock import local_today_factory
from app.forecast.present import money
from app.reports.export import ReportTable, calc_cell, export_table
from app.wealth.common import (
    check_cents,
    check_holders,
    event_rows,
    loan_schedule,
    loan_terms,
    movement_rows,
    plus_years,
    rate_entries,
)
from app.wealth.distinct import forget_distinct
from app.wealth.errors import LinkConflictError, WealthError
from app.wealth.splits import withheld_amounts

W_LOAN_REVIEW_SOON: Final = "W_LOAN_REVIEW_SOON"
W_LOAN_PLANNED_DUPLICATE: Final = "W_LOAN_PLANNED_DUPLICATE"
W_LOAN_COSTS_CHARGED: Final = "W_LOAN_COSTS_CHARGED"
DUPLICATE_TOL: Final = Decimal("0.01")  # 1 % of the installment (SPEC 5.8.5)
MIN_DAY: Final = date(1900, 1, 1)
NEW_EVENT: Final = -1  # the id of an event that is not stored yet: 0 is the initial disbursement
_FAR: Final = date(2200, 1, 1)

# (Spanish, English) names for the export
_COST_KINDS: Final = {
    m.LoanCostKind.OPENING_FEE: ("Comisión de apertura", "Opening fee"),
    m.LoanCostKind.APPRAISAL: ("Tasación", "Appraisal"),
    m.LoanCostKind.NOTARY: ("Notaría", "Notary"),
    m.LoanCostKind.REGISTRY: ("Registro", "Land registry"),
    m.LoanCostKind.AGENCY: ("Gestoría", "Administrative agency"),
    m.LoanCostKind.TAXES: ("Impuestos", "Taxes"),
    m.LoanCostKind.BROKER: ("Intermediario", "Broker"),
    m.LoanCostKind.OTHER: ("Otro", "Other"),
}
_COST_PAID: Final = {
    m.LoanCostPaid.CHARGED: ("Con un cargo aparte", "With a separate charge"),
    m.LoanCostPaid.WITHHELD: ("Descontado de una disposición", "Taken out of a disbursement"),
}

_Pct = Field(default=None, max_digits=9, decimal_places=4)
_Id = Field(default=None, ge=1, le=2**62)


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True, str_strip_whitespace=True)


class HolderShareIn(_In):
    holder_id: int = Field(ge=1, le=2**62)
    share_pct: Decimal = Field(gt=0, le=100, max_digits=7, decimal_places=4)


class LoanInput(_In):
    name: PlainText = Field(min_length=1, max_length=80)
    purpose: Literal["mortgage", "vehicle", "personal", "other"]
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    principal: Decimal = Field(gt=0, lt=Decimal("1e15"), max_digits=19, decimal_places=4)
    signed_on: date
    first_payment_on: date
    month_end: bool = False  # every payment on the last day of its month (0.1.0.dev10)
    n_payments: int = Field(ge=1, le=10_000)
    frequency: Literal["monthly", "quarterly", "semiannual", "annual"]
    system: Literal["french", "german", "bullet", "us_fixed", "us_arm"]
    day_count: Literal["30_360", "act_365", "act_360"] = "30_360"
    # 0.1.0.dev12: another day count for the interest-only installments; None = `day_count`
    grace_day_count: Literal["30_360", "act_365", "act_360"] | None = None
    rate_type: Literal["fixed", "variable", "mixed"]
    initial_rate_pct: Decimal = Field(max_digits=9, decimal_places=4)
    spread_pct: Decimal | None = _Pct
    fixed_months: int | None = Field(default=None, ge=0, le=600)
    review_months: int | None = Field(default=None, ge=1, le=120)
    floor_pct: Decimal | None = _Pct
    cap_pct: Decimal | None = _Pct
    arm_initial_cap_pct: Decimal | None = _Pct
    arm_periodic_cap_pct: Decimal | None = _Pct
    arm_lifetime_cap_pct: Decimal | None = _Pct
    charge_account_id: int | None = _Id
    # Only when creating: it becomes the first of its expenses (SPEC 16.3.13), edited there.
    opening_fee: Decimal | None = Field(
        default=None, ge=0, lt=Decimal("1e15"), max_digits=19, decimal_places=4
    )
    review_notice_days: int | None = Field(default=None, ge=1, le=90)
    include_in_forecast: bool = True
    holders: list[HolderShareIn] = Field(default_factory=list, max_length=20)
    # Only when creating (0.1.0.dev10): an interest-only period from the signing, stored as a
    # `grace` event on the signing date. Editing it afterwards is done in the events.
    initial_grace: int | None = Field(default=None, ge=1, le=GRACE_MAX)


class RateInput(_In):
    effective_from: date
    kind: Literal["index", "rate"]
    value_pct: Decimal = Field(ge=-10, le=100, max_digits=9, decimal_places=4)


class EventInput(_In):
    kind: Literal["prepayment", "grace", "novation", "disbursement"]
    on_date: date
    amount: Decimal | None = Field(
        default=None, gt=0, lt=Decimal("1e15"), max_digits=19, decimal_places=4
    )
    fee: Decimal | None = Field(
        default=None, ge=0, lt=Decimal("1e15"), max_digits=19, decimal_places=4
    )
    mode: Literal["reduce_term", "reduce_payment"] | None = None
    periods: int | None = Field(default=None, ge=1, le=600)
    # of a partial prepayment between two installments; without one, in the next installment
    interest_charge: Literal["next_installment", "deducted", "separate"] | None = None


class LoanPreviewInput(LoanInput):
    loan_id: int | None = _Id


class RatePreviewInput(RateInput):
    rid: int | None = _Id


class EventPreviewInput(EventInput):
    eid: int | None = _Id


def pct_text(value: Decimal | None) -> str | None:
    """A rate with its own scale (4 decimals), SPEC 9."""
    return None if value is None else format(value.quantize(Decimal("0.0001")), "f")


def current_installment(schedule: Schedule, today: date) -> Installment | None:
    """The next installment on or after today, or None once the loan is over."""
    last = end_date(schedule)
    for x in schedule.installments:
        if today <= x.due <= last:
            return x
    return None


def planned_duplicates(
    session: Session, row: m.Loan, schedule: Schedule, today: date
) -> list[m.PlannedItem]:
    """The active planned expenses that look like the installment (SPEC 5.8.5)."""
    installment = current_installment(schedule, today)
    if installment is None or not row.include_in_forecast or row.archived_at is not None:
        return []
    step = step_months(schedule.terms.frequency)
    recurrences = {"monthly"}
    recurrences.add({1: "monthly", 3: "quarterly", 6: "semiannual", 12: "yearly"}[step])
    items = session.scalars(
        select(m.PlannedItem)
        .where(
            m.PlannedItem.active.is_(True),
            m.PlannedItem.direction == m.PlannedDirection.EXPENSE,
            m.PlannedItem.currency == row.currency,
        )
        .order_by(m.PlannedItem.id)
    )
    tolerance = installment.payment * DUPLICATE_TOL
    return [
        item
        for item in items
        if item.recurrence.value in recurrences
        and (item.account_id is None or item.account_id == row.charge_account_id)
        and (item.until is None or item.until >= today)
        and abs(item.amount - installment.payment) <= tolerance
    ]


def schedule_dues(
    schedule: Schedule, account_id: int | None, withheld: Mapping[int, Decimal] | None = None
) -> dict[tuple[str, int], LoanDue]:
    """Everything of a loan that can be linked, by (kind, seq). `withheld`: what the bank kept of
    each disbursement (`withheld_amounts`)."""
    found = loan_dues(schedule, account_id, MIN_DAY, _FAR)
    entries = loan_disbursements(schedule, account_id, withheld)
    return {(d.kind, d.seq): d for d in [*found, *entries]}


def payment_differs(due: LoanDue, amount_abs: Decimal) -> bool:
    return abs(amount_abs - due.expected) > PAYMENT_DIFFERS


def _resplit(due: LoanDue, rows: Sequence[MovementRow]) -> dict[int, LoanSplit] | None:
    """The new split of the movements already linked to `due`, or None if they no longer fit."""
    if any(r.currency != due.currency for r in rows):
        return None
    if due.kind == "installment":
        [row] = rows
        split = split_payment(due, abs(row.amount)) if row.account_id == due.account_id else None
        return None if split is None else {row.id: split}
    if due.kind == "disbursement" and not all(eligible_by_hand(due, r) for r in rows):
        return None
    return split_event(due, rows)


def plan_relink(
    session: Session, loan_id: int, charge_account_id: int | None, schedule: Schedule
) -> tuple[list[tuple[m.LoanPaymentLink, LoanDue, LoanSplit]], list[dict[str, int | str]]]:
    """What the applied links of a loan become with `schedule` (SPEC 5.13.7), and the ones it no
    longer covers. Reads only."""
    links = list(
        session.scalars(
            select(m.LoanPaymentLink).where(
                m.LoanPaymentLink.loan_id == loan_id,
                m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
            )
        )
    )
    if not links:
        return [], []
    withheld = withheld_amounts(session, [loan_id]).get(loan_id)
    dues = schedule_dues(schedule, charge_account_id, withheld)
    movements = {
        r.id: r for r in movement_rows(session, m.Movement.id.in_([x.movement_id for x in links]))
    }
    groups: dict[tuple[str, int], list[m.LoanPaymentLink]] = {}  # an event has several movements
    for link in links:
        groups.setdefault((link.kind.value, link.seq), []).append(link)
    broken: list[dict[str, int | str]] = []
    updates = []
    for (kind, seq), group in groups.items():
        due = dues.get((kind, seq))
        splits = None if due is None else _resplit(due, [movements[x.movement_id] for x in group])
        if due is None or splits is None:
            broken += [
                {"link_id": x.id, "kind": kind, "seq": seq, "movement_id": x.movement_id}
                for x in group
            ]
        else:
            updates += [(x, due, splits[x.movement_id]) for x in group]
    return updates, broken


def relink(session: Session, row: m.Loan, schedule: Schedule) -> None:
    """Recompute the applied links with the new schedule (SPEC 5.13.7), or refuse the change."""
    updates, broken = plan_relink(session, row.id, row.charge_account_id, schedule)
    if broken:
        raise LinkConflictError(broken[:500])
    for link, due, split in updates:
        link.due_on = due.due
        link.principal, link.interest, link.fee = split.principal, split.interest, split.fee


def _conflicts(
    session: Session, loan_id: int, charge_account_id: int | None, schedule: Schedule
) -> list[int]:
    _updates, broken = plan_relink(session, loan_id, charge_account_id, schedule)
    return [int(x["link_id"]) for x in broken[:500]]


def _left_without_initial(session: Session, loan_id: int, schedule: Schedule) -> list[m.LoanCost]:
    """The expenses taken out of an initial disbursement that `schedule` no longer has, because
    the entered ones already are the whole loan."""
    if any(d.seq == 0 for d in loan_disbursements(schedule, None)):
        return []
    return list(
        session.scalars(
            select(m.LoanCost).where(
                m.LoanCost.loan_id == loan_id,
                m.LoanCost.paid == m.LoanCostPaid.WITHHELD,
                m.LoanCost.disbursement_id.is_(None),
            )
        )
    )


def _opening_fee(session: Session, loan_id: int) -> Decimal | None:
    found = session.scalars(
        select(m.LoanCost.amount).where(
            m.LoanCost.loan_id == loan_id, m.LoanCost.kind == m.LoanCostKind.OPENING_FEE
        )
    ).all()
    return sum(found, Decimal(0)) if found else None


def _check_no_costs(session: Session, event_id: int) -> None:
    """A disbursement stays while it has expenses taken out of it."""
    if session.scalar(select(m.LoanCost.id).where(m.LoanCost.disbursement_id == event_id).limit(1)):
        raise WealthError("E_LOAN_EVENT_HAS_COSTS")


def _initial_events(data: LoanInput) -> list[LoanEventRow]:
    """The events a new loan is created with: the interest-only period from the signing."""
    if data.initial_grace is None:
        return []
    return [LoanEventRow(0, "grace", data.signed_on, None, None, None, data.initial_grace)]


def _check_event_shape(data: EventInput) -> None:
    """Amounts in cents and the columns each kind has (the checks of the table)."""
    check_cents(data.amount, "E_LOAN_AMOUNT_SCALE")
    check_cents(data.fee, "E_LOAN_AMOUNT_SCALE")
    prepayment = data.kind == "prepayment"
    with_amount = data.kind in ("prepayment", "disbursement")
    if (
        (data.amount is not None) != with_amount
        or (data.mode is not None) != prepayment
        or (data.fee is not None and not prepayment)
        or (data.periods is not None) == with_amount
        or (data.interest_charge is not None and not prepayment)
    ):
        raise WealthError("E_LOAN_EVENT_CONFLICT")


def _interest_charge(data: EventInput) -> InterestCharge | None:
    if data.kind != "prepayment":
        return None
    return data.interest_charge or "next_installment"


def _forget_dismissed(session: Session, loan_id: int, event_id: int, *, keep: str = "") -> None:
    """The dismissed links of an event that is gone, or that is no longer of that kind."""
    kinds = {m.LoanDueKind.PREPAYMENT, m.LoanDueKind.DISBURSEMENT}
    session.execute(
        delete(m.LoanPaymentLink).where(
            m.LoanPaymentLink.loan_id == loan_id,
            m.LoanPaymentLink.kind.in_([k for k in kinds if k.value != keep]),
            m.LoanPaymentLink.seq == event_id,
            m.LoanPaymentLink.status == m.LoanLinkStatus.DISMISSED,
        )
    )


def _months(start: date, end: date) -> int:
    return (end.year - start.year) * 12 + end.month - start.month


def _outlook(schedule: Schedule, after_seq: int) -> dict[str, Any]:
    """The loan from the installment after `after_seq` on."""
    rest = [x for x in schedule.installments if x.seq > after_seq]
    return {
        "payment": rest[0].payment if rest else None,
        "installments": len(rest),
        "last_due": end_date(schedule),
        "interest_remaining": sum((x.interest for x in rest), Decimal(0))
        + sum((e.interest for e in schedule.events if e.after_seq >= after_seq), Decimal(0)),
    }


def total_interest(schedule: Schedule, until: date = _FAR) -> Decimal:
    """Of the installments and of the prepayments that charge theirs at once (SPEC 16.3.12)."""
    return sum((x.interest for x in schedule.installments if x.due <= until), Decimal(0)) + sum(
        (e.interest for e in schedule.events if e.on <= until), Decimal(0)
    )


def _current_rate(schedule: Schedule, installment: Installment | None) -> Decimal:
    """A loan repaid in its first period has no installments: the rate it was signed with."""
    if installment is not None:
        return installment.rate
    return schedule.installments[-1].rate if schedule.installments else schedule.terms.initial_rate


def is_cancellation(e: AppliedEvent) -> bool:
    return e.kind == "prepayment" and e.balance_after == 0


def _prepayment_view(schedule: Schedule, event_id: int) -> dict[str, Any]:
    """What a prepayment costs and what it leaves in the next installment (SPEC 16.3.12)."""
    e = next(x for x in schedule.events if x.event_id == event_id and x.kind == "prepayment")
    inside = [
        x
        for x in schedule.events
        if x.after_seq == e.after_seq
        and x.kind in ("prepayment", "disbursement")
        and boundary_of(schedule.terms, x.on) is None
    ]
    following = next((x for x in schedule.installments if x.seq == e.after_seq + 1), None)
    deferred = e.accrued - e.interest
    return {
        "principal": money(e.principal),
        "accrued": money(e.accrued),
        "interest": money(e.interest),
        "fee": money(e.fee),
        "charge": money(e.charge),
        "cancels": is_cancellation(e),
        "on_payment_date": boundary_of(schedule.terms, e.on) is not None,
        "next": None
        if following is None
        else {
            "due": following.due,
            "payment": money(following.payment),
            "interest": money(following.interest),
            # with the old principal and with the new one, when nothing else is in the period
            "parts": [money(deferred), money(following.interest - deferred)]
            if [x.event_id for x in inside] == [e.event_id]
            else None,
        },
    }


class LoansService:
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

    def list(self, actor: Actor) -> builtins.list[dict[str, Any]]:
        require_viewer(actor)
        today = self._today()
        with self._factory() as session:
            rows = session.scalars(select(m.Loan).order_by(m.Loan.id))
            return [
                self._view(session, row, loan_schedule(session, row, today), today) for row in rows
            ]

    def _view(
        self, session: Session, row: m.Loan, schedule: Schedule, today: date
    ) -> dict[str, Any]:
        holders = session.execute(
            select(m.LoanHolder.holder_id, m.Holder.display_name, m.LoanHolder.share_pct)
            .join(m.Holder, m.Holder.id == m.LoanHolder.holder_id)
            .where(m.LoanHolder.loan_id == row.id)
            .order_by(m.LoanHolder.holder_id)
        )
        assets = session.execute(
            select(m.LoanAsset.asset_id, m.Asset.name, m.LoanAsset.share_pct)
            .join(m.Asset, m.Asset.id == m.LoanAsset.asset_id)
            .where(m.LoanAsset.loan_id == row.id)
            .order_by(m.LoanAsset.asset_id)
        )
        account = (
            None if row.charge_account_id is None else session.get(m.Account, row.charge_account_id)
        )
        debt = outstanding(schedule, today)
        installment = current_installment(schedule, today)
        review = next_review(schedule, today)
        warnings = [w for w in schedule.warnings]
        next_info = None
        if review is not None:
            days = (review.on - today).days
            next_info = {"date": review.on, "days": days, "after_seq": review.after_seq}
            if row.review_notice_days is not None and days <= row.review_notice_days:
                warnings.append(W_LOAN_REVIEW_SOON)
        if row.archived_at is not None:
            status = "archived"
        elif today >= end_date(schedule):
            status = "repaid"
        else:
            status = "active"
        # before the signing there is no debt yet: nothing has been repaid either
        repaid = (
            Decimal(0)
            if today < row.signed_on
            else (row.principal - debt) / row.principal * Decimal(100)
        )
        return {
            "id": row.id,
            "name": row.name,
            "purpose": row.purpose.value,
            "currency": row.currency,
            "principal": money(row.principal),
            "signed_on": row.signed_on,
            "first_payment_on": row.first_payment_on,
            "month_end": row.month_end,
            "n_payments": row.n_payments,
            "frequency": row.frequency.value,
            "system": row.system.value,
            "day_count": row.day_count.value,
            "grace_day_count": None if row.grace_day_count is None else row.grace_day_count.value,
            "rate_type": row.rate_type.value,
            "initial_rate_pct": pct_text(row.initial_rate_pct),
            "spread_pct": pct_text(row.spread_pct),
            "fixed_months": row.fixed_months,
            "review_months": row.review_months,
            "floor_pct": pct_text(row.floor_pct),
            "cap_pct": pct_text(row.cap_pct),
            "arm_initial_cap_pct": pct_text(row.arm_initial_cap_pct),
            "arm_periodic_cap_pct": pct_text(row.arm_periodic_cap_pct),
            "arm_lifetime_cap_pct": pct_text(row.arm_lifetime_cap_pct),
            "charge_account_id": row.charge_account_id,
            "charge_account_name": None if account is None else account.name,
            "opening_fee": money(_opening_fee(session, row.id)),
            "review_notice_days": row.review_notice_days,
            "include_in_forecast": row.include_in_forecast,
            "archived": row.archived_at is not None,
            "status": status,
            "outstanding": money(debt),
            "amortized_pct": money(repaid),
            "payment": None if installment is None else money(installment.payment),
            "payment_due": None if installment is None else installment.due,
            "rate": pct_text(_current_rate(schedule, installment)),
            "next_review": next_info,
            "review_soon": W_LOAN_REVIEW_SOON in warnings,
            "end_on": end_date(schedule),
            "holders": [
                {"holder_id": h, "name": n, "share_pct": pct_text(s)} for h, n, s in holders
            ],
            "assets": [{"asset_id": a, "name": n, "share_pct": pct_text(s)} for a, n, s in assets],
            "warnings": warnings,
        }

    def detail(self, actor: Actor, loan_id: int) -> dict[str, Any]:
        require_viewer(actor)
        today = self._today()
        with self._factory() as session:
            row = self._loan(session, loan_id)
            schedule = loan_schedule(session, row, today)
            rates = session.scalars(
                select(m.LoanRatePeriod)
                .where(m.LoanRatePeriod.loan_id == loan_id)
                .order_by(m.LoanRatePeriod.effective_from)
            )
            events = session.scalars(
                select(m.LoanEvent)
                .where(m.LoanEvent.loan_id == loan_id)
                .order_by(m.LoanEvent.on_date, m.LoanEvent.id)
            )
            links = self._links(session, row, schedule)
            paid, total = total_interest(schedule, today), total_interest(schedule)
            cancelled = {e.event_id for e in schedule.events if is_cancellation(e)}
            return {
                **self._view(session, row, schedule, today),
                "rates": [
                    {
                        "id": r.id,
                        "effective_from": r.effective_from,
                        "kind": r.kind.value,
                        "value_pct": pct_text(r.value_pct),
                    }
                    for r in rates
                ],
                "events": [
                    {
                        "id": e.id,
                        "kind": e.kind.value,
                        "on_date": e.on_date,
                        "amount": money(e.amount),
                        "fee": money(e.fee),
                        "mode": None if e.mode is None else e.mode.value,
                        "periods": e.periods,
                        "interest_charge": None
                        if e.interest_charge is None
                        else e.interest_charge.value,
                        "cancels": e.id in cancelled,
                    }
                    for e in events
                ],
                "reviews": _reviews(schedule),
                "years": _years(schedule),
                "interest_paid": money(paid),
                "interest_pending": money(total - paid),
                "interest_total": money(total),
                "prepayment_fees": money(sum((e.fee for e in schedule.events), Decimal(0))),
                "links": sorted(links, key=lambda x: (x["due_on"], x["id"])),
            }

    @staticmethod
    def _links(session: Session, row: m.Loan, schedule: Schedule) -> builtins.list[dict[str, Any]]:
        """The applied links of the loan with their movement; an event may have several."""
        found = session.execute(
            select(m.LoanPaymentLink, m.Movement)
            .join(m.Movement, m.Movement.id == m.LoanPaymentLink.movement_id)
            .where(
                m.LoanPaymentLink.loan_id == row.id,
                m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
            )
            .order_by(m.LoanPaymentLink.id)
        ).all()
        withheld = withheld_amounts(session, [row.id]).get(row.id) if found else None
        dues = schedule_dues(schedule, row.charge_account_id, withheld) if found else {}
        paid: dict[tuple[str, int], Decimal] = {}
        for link, movement in found:
            key = (link.kind.value, link.seq)
            paid[key] = paid.get(key, Decimal(0)) + abs(movement.amount)
        return [
            {
                "id": link.id,
                "kind": link.kind.value,
                "seq": link.seq,
                "due_on": link.due_on,
                "movement_id": movement.id,
                "trade_date": movement.trade_date,
                "amount": money(movement.amount),
                "principal": money(link.principal),
                "interest": money(link.interest),
                "fee": money(link.fee),
                "differs": payment_differs(dues[key], paid[key]) if key in dues else False,
            }
            for link, movement in found
            for key in [(link.kind.value, link.seq)]
        ]

    def schedule(self, actor: Actor, loan_id: int) -> dict[str, Any]:
        require_viewer(actor)
        today = self._today()
        with self._factory() as session:
            row = self._loan(session, loan_id)
            schedule = loan_schedule(session, row, today)
            links = self._links(session, row, schedule)

        linked: dict[tuple[str, int], builtins.list[dict[str, Any]]] = {}
        for link in links:
            shown = {k: link[k] for k in ("id", "movement_id", "differs")}
            linked.setdefault((link["kind"], link["seq"]), []).append(shown)

        installments = schedule.installments
        return {
            "currency": row.currency,
            "installments": [
                {
                    "seq": x.seq,
                    "due": x.due,
                    "rate": pct_text(x.rate),
                    "payment": money(x.payment),
                    "interest": money(x.interest),
                    "principal": money(x.principal),
                    "balance_after": money(x.balance_after),
                    "grace": x.grace,
                    "rate_source": x.rate_source,
                    "link": next(iter(linked.get(("installment", x.seq), ())), None),
                }
                for x in installments
            ],
            "events": [
                {
                    "id": e.event_id,
                    "after_seq": e.after_seq,
                    "date": e.on,
                    "kind": e.kind,
                    "principal": money(e.principal),
                    "interest": money(e.interest),
                    "fee": money(e.fee),
                    "balance_after": money(e.balance_after),
                    "cancels": is_cancellation(e),
                    "links": linked.get((e.kind, e.event_id), []),
                }
                for e in schedule.events
            ],
            "reviews": _reviews(schedule),
            "years": _years(schedule),
            "totals": {
                "payments": money(sum((x.payment for x in installments), Decimal(0))),
                "interest": money(total_interest(schedule)),
                "principal": money(sum((x.principal for x in installments), Decimal(0))),
                "prepaid": money(
                    sum(
                        (e.principal for e in schedule.events if e.kind == "prepayment"), Decimal(0)
                    )
                ),
                "disbursed": money(
                    sum(
                        (e.principal for e in schedule.events if e.kind == "disbursement"),
                        Decimal(0),
                    )
                ),
                "prepayment_fees": money(sum((e.fee for e in schedule.events), Decimal(0))),
            },
            "warnings": [*schedule.warnings],
        }

    def export_schedule(
        self, actor: Actor, loan_id: int, fmt: Literal["csv", "xlsx", "ods"], *, locale: str = "es"
    ) -> tuple[bytes, str]:
        """(content, media type). Audited with ids only."""
        require_viewer(actor)
        if fmt not in ("csv", "xlsx", "ods"):
            raise WealthError("E_REPORT_EXPORT")
        today = self._today()
        with self._factory() as session:
            row = self._loan(session, loan_id)
            schedule = loan_schedule(session, row, today)
            name = row.name
            costs = session.scalars(
                select(m.LoanCost)
                .where(m.LoanCost.loan_id == loan_id)
                .order_by(m.LoanCost.on_date, m.LoanCost.id)
            ).all()
        en = locale == "en"
        header = (
            ["Loan", "No.", "Date", "Rate %", "Payment", "Interest", "Principal", "Balance",
             "Grace"]
            if en
            else ["Préstamo", "Núm.", "Fecha", "Tipo %", "Cuota", "Intereses", "Capital",
                  "Pendiente", "Carencia"]
        )  # fmt: skip
        yes, no = ("yes", "no") if en else ("sí", "no")
        rows: builtins.list[builtins.list[str | Decimal | date | None]] = [
            [name, Decimal(x.seq), x.due, x.rate, x.payment, x.interest, x.principal,
             x.balance_after, yes if x.grace else no]
            for x in schedule.installments
        ]  # fmt: skip
        titles = (
            ["Totals by year", "Year", "Payments", "Interest", "Principal", "Prepaid",
             "Prepayment fees"]
            if en
            else ["Totales por año", "Año", "Cuotas", "Intereses", "Capital", "Amortizado antes",
                  "Comisiones"]
        )  # fmt: skip
        rows.append([None] * len(header))
        rows.append([*titles, None, None])
        rows.extend(
            [name, Decimal(y.year), y.payments, y.interest, y.principal, y.prepaid,
             y.prepayment_fees, None, None]
            for y in schedule.years
        )  # fmt: skip
        if costs:
            rows.append([None] * len(header))
            rows.append(
                ["Fees and expenses", "No.", "Date", "Concept", "Detail", "Amount",
                 "How it was paid", None, None]
                if en
                else ["Comisiones y gastos", "Núm.", "Fecha", "Concepto", "Detalle", "Importe",
                      "Cómo se pagó", None, None]
            )  # fmt: skip
            rows.extend(
                [name, Decimal(n), c.on_date, _COST_KINDS[c.kind][en], c.detail,
                 calc_cell(c.amount), _COST_PAID[c.paid][en], None, None]
                for n, c in enumerate(costs, 1)
            )  # fmt: skip
        content, media = export_table(
            "loan_schedule", ReportTable(header, rows), fmt, locale=locale
        )
        with self._factory.begin() as session:
            write_audit(
                session.connection(),
                AuditAction.LOAN_SCHEDULE_EXPORT,
                object_type="loan",
                object_id=loan_id,
                detail={"format": fmt, "rows": len(schedule.installments)},
                actor=actor,
            )
        return content, media

    # ------------------------------------------------------------------ previews (SPEC 9)
    # They validate as the save does, write nothing and are open to `viewer`.

    def preview(self, data: LoanPreviewInput, actor: Actor) -> dict[str, Any]:
        """The loan as it would be created, or edited (`loan_id`)."""
        require_viewer(actor)
        today = self._today()
        loan_id = data.loan_id
        loan = LoanInput.model_validate(data.model_dump(exclude={"loan_id"}))
        with self._factory() as session:
            archived_at = None
            rates: builtins.list[RateEntry] = []
            events: builtins.list[LoanEventRow] = []
            if loan_id is None:
                total = session.scalar(select(func.count()).select_from(m.Loan))
                if (total or 0) >= LOAN_LIMIT:
                    raise WealthError("E_LOAN_LIMIT")
                events = _initial_events(loan)
            else:
                archived_at = self._loan(session, loan_id).archived_at
                rates, events = rate_entries(session, loan_id), event_rows(session, loan_id)
            self._validate(session, loan, loan_id)
            schedule = build_schedule(self._terms(loan, loan_id or 0), rates, events, today)
            draft = m.Loan()  # never added to the session
            self._assign(draft, loan)
            draft.archived_at = archived_at
            warnings = [*schedule.warnings]
            if loan_id is not None and _left_without_initial(session, loan_id, schedule):
                warnings.append(W_LOAN_COSTS_CHARGED)
            review = next_review(schedule, today)
            if (
                review is not None
                and loan.review_notice_days is not None
                and (review.on - today).days <= loan.review_notice_days
            ):
                warnings.append(W_LOAN_REVIEW_SOON)
            conflicts = (
                []
                if loan_id is None
                else _conflicts(session, loan_id, loan.charge_account_id, schedule)
            )
        first = schedule.installments[0] if schedule.installments else None
        return {
            "currency": loan.currency,
            "rate_pct": pct_text(_current_rate(schedule, first)),
            "first": None
            if first is None
            else {
                "seq": first.seq,
                "due": first.due,
                "payment": money(first.payment),
                "interest": money(first.interest),
                "principal": money(first.principal),
                "balance_after": money(first.balance_after),
            },
            "installments": len(schedule.installments),
            "last_due": end_date(schedule),
            "total_interest": money(total_interest(schedule)),
            "total_payments": money(sum((x.payment for x in schedule.installments), Decimal(0))),
            "warnings": warnings,
            "link_conflicts": conflicts,
        }

    def preview_rate(self, loan_id: int, data: RatePreviewInput, actor: Actor) -> dict[str, Any]:
        """The rate a review would apply, and what it changes."""
        require_viewer(actor)
        today = self._today()
        with self._factory() as session:
            loan = self._loan(session, loan_id)
            self._check_rate_entry(session, loan_id, data, data.rid)
            terms = loan_terms(loan)
            stored = self._rows(session, m.LoanRatePeriod, loan_id, data.rid)
            events = event_rows(session, loan_id)
            entry = RateEntry(data.effective_from, data.kind, data.value_pct)
            rates = [RateEntry(r.effective_from, r.kind.value, r.value_pct) for r in stored]
            before = loan_schedule(session, loan, today)
            after = build_schedule(terms, [*rates, entry], events, today)
            conflicts = _conflicts(session, loan_id, loan.charge_account_id, after)
        after_seq = boundary_of(terms, data.effective_from)
        if after_seq is None:  # pragma: no cover - build_schedule refuses any other date
            raise WealthError("E_LOAN_RATE_DATE", field="effective_from")
        indexed = data.kind == "index"
        raw: Decimal = data.value_pct
        caps: tuple[str, ...] = ()
        if indexed:
            raw, caps = review_limits(after, after_seq, data.value_pct)
        applied = next((x.rate for x in after.installments if x.seq == after_seq + 1), None)
        old, new = _outlook(before, after_seq), _outlook(after, after_seq)
        return {
            "effective_from": data.effective_from,
            "after_seq": after_seq,
            "kind": data.kind,
            "index_pct": pct_text(data.value_pct) if indexed else None,
            "spread_pct": pct_text(terms.spread) if indexed else None,
            "raw_rate_pct": pct_text(raw),
            "rate_pct": pct_text(applied),
            "caps_applied": list(caps),
            "payment_before": money(old["payment"]),
            "payment_after": money(new["payment"]),
            "total_interest_before": money(total_interest(before)),
            "total_interest_after": money(total_interest(after)),
            "warnings": [*after.warnings],
            "link_conflicts": conflicts,
        }

    def preview_event(self, loan_id: int, data: EventPreviewInput, actor: Actor) -> dict[str, Any]:
        """What a prepayment, grace or novation changes. ``before``: the loan without it (without
        the stored event when editing one)."""
        require_viewer(actor)
        _check_event_shape(data)
        today = self._today()
        with self._factory() as session:
            loan = self._loan(session, loan_id)
            self._check_event_entry(session, loan_id, data, data.eid)
            terms = loan_terms(loan)
            rates = rate_entries(session, loan_id)
            events = [x for x in event_rows(session, loan_id) if x.id != data.eid]
            entry = LoanEventRow(
                data.eid or NEW_EVENT, data.kind, data.on_date, data.amount, data.fee, data.mode,
                data.periods, _interest_charge(data),
            )  # fmt: skip
            before = build_schedule(terms, rates, events, today)
            after = build_schedule(terms, rates, [*events, entry], today)
            conflicts = _conflicts(session, loan_id, loan.charge_account_id, after)
            moved = _left_without_initial(session, loan_id, after)
        after_seq: int | None
        after_seq = None if data.kind == "disbursement" else boundary_of(terms, data.on_date)
        if after_seq is None and data.kind in ("prepayment", "disbursement"):
            # any day: from the installment of its period on
            after_seq = sum(1 for x in after.installments if x.due < data.on_date)
        if after_seq is None:  # pragma: no cover - build_schedule refuses any other date
            raise WealthError("E_LOAN_EVENT_DATE", field="on_date")
        old, new = _outlook(before, after_seq), _outlook(after, after_seq)
        diff = {
            "payment": money((new["payment"] or Decimal(0)) - (old["payment"] or Decimal(0))),
            "installments": new["installments"] - old["installments"],
            "months": _months(old["last_due"], new["last_due"]),
            "interest": money(new["interest_remaining"] - old["interest_remaining"]),
        }
        if old["payment"] is None or new["payment"] is None:
            diff["payment"] = money(Decimal(0))  # no installment left on one side
        for side in (old, new):
            side["payment"] = money(side["payment"])
            side["interest_remaining"] = money(side["interest_remaining"])
        return {
            "kind": data.kind,
            "date": data.on_date,
            "after_seq": after_seq,
            "amount": money(data.amount),
            "fee": money(data.fee),
            "mode": data.mode,
            "prepayment": _prepayment_view(after, entry.id) if data.kind == "prepayment" else None,
            "before": old,
            "after": new,
            "diff": diff,
            "warnings": [*after.warnings, *([W_LOAN_COSTS_CHARGED] if moved else [])],
            "link_conflicts": conflicts,
        }

    def event_day(self, loan_id: int, on: date, actor: Actor) -> dict[str, Any]:
        """What the form of a prepayment needs to know of a date: what is owed and whether a
        payment is due (the interest up to it then goes in that payment)."""
        require_viewer(actor)
        with self._factory() as session:
            schedule = loan_schedule(session, self._loan(session, loan_id), self._today())
        return {
            "date": on,
            "outstanding": money(outstanding(schedule, on)),
            "on_payment_date": boundary_of(schedule.terms, on) is not None,
        }

    # ------------------------------------------------------------------ writes

    def _validate(self, session: Session, data: LoanInput, loan_id: int | None) -> None:
        today = self._today()
        other = select(m.Loan.id).where(func.lower(m.Loan.name) == data.name.lower())
        if loan_id is not None:
            other = other.where(m.Loan.id != loan_id)
        if session.scalar(other.limit(1)) is not None:
            raise WealthError("E_NAME_CONFLICT", field="name")
        check_cents(data.principal, "E_LOAN_AMOUNT_SCALE")
        check_cents(data.opening_fee, "E_LOAN_AMOUNT_SCALE")
        if not MIN_DAY <= data.signed_on <= add_months(today, 12):
            raise WealthError("E_LOAN_FIRST_PAYMENT", field="signed_on")
        if data.first_payment_on > plus_years(today, 50):
            raise WealthError("E_LOAN_FIRST_PAYMENT", field="first_payment_on")
        if data.charge_account_id is not None:
            account = session.get(m.Account, data.charge_account_id)
            if account is None or not account.cash_tracking or account.currency != data.currency:
                raise WealthError("E_LOAN_ACCOUNT", field="charge_account_id")
        check_holders(session, [(h.holder_id, h.share_pct) for h in data.holders])

    @staticmethod
    def _terms(data: LoanInput, loan_id: int) -> LoanTerms:
        return LoanTerms(
            id=loan_id,
            currency=data.currency,
            principal=data.principal,
            signed_on=data.signed_on,
            first_payment_on=data.first_payment_on,
            n_payments=data.n_payments,
            frequency=data.frequency,
            system=data.system,
            day_count=data.day_count,
            grace_day_count=data.grace_day_count,
            rate_type=data.rate_type,
            initial_rate=data.initial_rate_pct,
            spread=data.spread_pct,
            fixed_months=data.fixed_months,
            review_months=data.review_months,
            floor=data.floor_pct,
            cap=data.cap_pct,
            arm_initial_cap=data.arm_initial_cap_pct,
            arm_periodic_cap=data.arm_periodic_cap_pct,
            arm_lifetime_cap=data.arm_lifetime_cap_pct,
            month_end=data.month_end,
        )

    @staticmethod
    def _assign(row: m.Loan, data: LoanInput) -> None:
        for key, value in data.model_dump(
            exclude={"holders", "initial_grace", "opening_fee"}
        ).items():
            setattr(row, key, value)

    @staticmethod
    def _set_holders(session: Session, loan_id: int, data: LoanInput) -> None:
        current = {
            h.holder_id: h
            for h in session.scalars(select(m.LoanHolder).where(m.LoanHolder.loan_id == loan_id))
        }
        for share in data.holders:
            row = current.pop(share.holder_id, None)
            if row is None:
                session.add(
                    m.LoanHolder(
                        loan_id=loan_id, holder_id=share.holder_id, share_pct=share.share_pct
                    )
                )
            elif row.share_pct != share.share_pct:
                row.share_pct = share.share_pct
        for row in current.values():
            session.delete(row)

    def create(self, data: LoanInput, actor: Actor) -> int:
        require_admin(actor)
        today = self._today()
        with acting_as(actor), self._factory.begin() as session:
            total = session.scalar(select(func.count()).select_from(m.Loan))
            if (total or 0) >= LOAN_LIMIT:
                raise WealthError("E_LOAN_LIMIT")
            self._validate(session, data, None)
            build_schedule(self._terms(data, 0), [], _initial_events(data), today)  # LoanError
            row = m.Loan()
            self._assign(row, data)
            session.add(row)
            session.flush()
            self._set_holders(session, row.id, data)
            if data.initial_grace is not None:
                session.add(
                    m.LoanEvent(
                        loan_id=row.id,
                        kind=m.LoanEventKind.GRACE,
                        on_date=data.signed_on,
                        periods=data.initial_grace,
                    )
                )
            if data.opening_fee:
                session.add(
                    m.LoanCost(
                        loan_id=row.id,
                        kind=m.LoanCostKind.OPENING_FEE,
                        on_date=data.signed_on,
                        amount=data.opening_fee,
                    )
                )
            return row.id

    def update(self, loan_id: int, data: LoanInput, actor: Actor) -> builtins.list[str]:
        """Returns the warnings of the change, as `set_event`."""
        require_admin(actor)
        today = self._today()
        with acting_as(actor), self._factory.begin() as session:
            row = self._loan(session, loan_id)
            if data.initial_grace is not None:  # only when adding: later it is an event
                raise WealthError("E_RANGE", field="initial_grace")
            if data.opening_fee is not None:  # the same: later it is one of the expenses
                raise WealthError("E_RANGE", field="opening_fee")
            self._validate(session, data, loan_id)
            schedule = build_schedule(
                self._terms(data, loan_id),
                rate_entries(session, loan_id),
                event_rows(session, loan_id),
                today,
            )
            self._assign(row, data)
            warnings = self._settle(session, row, schedule)
            self._set_holders(session, loan_id, data)
            return warnings

    def set_assets(
        self, loan_id: int, shares: Sequence[tuple[int, Decimal | None]], actor: Actor
    ) -> None:
        require_admin(actor)
        ids = [a for a, _ in shares]
        given = [s for _, s in shares if s is not None]
        if len(set(ids)) != len(ids) or (
            given and (len(given) != len(shares) or sum(given, Decimal(0)) != 100)
        ):
            raise WealthError("E_LOAN_ASSET_SHARES")
        with acting_as(actor), self._factory.begin() as session:
            self._loan(session, loan_id)
            found = set(session.scalars(select(m.Asset.id).where(m.Asset.id.in_(ids))))
            if found != set(ids):
                raise WealthError("E_ASSET_NOT_FOUND")
            current = {
                x.asset_id: x
                for x in session.scalars(select(m.LoanAsset).where(m.LoanAsset.loan_id == loan_id))
            }
            for asset_id, share in shares:
                row = current.pop(asset_id, None)
                if row is None:
                    session.add(m.LoanAsset(loan_id=loan_id, asset_id=asset_id, share_pct=share))
                elif row.share_pct != share:
                    row.share_pct = share
            for row in current.values():
                session.delete(row)

    def _recompute(self, session: Session, row: m.Loan) -> builtins.list[str]:
        session.flush()
        return self._settle(session, row, loan_schedule(session, row, self._today()))

    @staticmethod
    def _settle(session: Session, row: m.Loan, schedule: Schedule) -> builtins.list[str]:
        """The links with the new schedule, and the expenses of an initial disbursement that is no
        longer there: they become charged apart (SPEC 16.3.13), and that is told."""
        relink(session, row, schedule)
        moved = _left_without_initial(session, row.id, schedule)
        for cost in moved:
            cost.paid = m.LoanCostPaid.CHARGED
        return [W_LOAN_COSTS_CHARGED] if moved else []

    def _check_rate_entry(
        self, session: Session, loan_id: int, data: RateInput, rate_id: int | None
    ) -> None:
        if data.effective_from > plus_years(self._today(), 50):
            raise WealthError("E_LOAN_RATE_DATE", field="effective_from")
        clash = session.scalar(
            select(m.LoanRatePeriod.id).where(
                m.LoanRatePeriod.loan_id == loan_id,
                m.LoanRatePeriod.effective_from == data.effective_from,
            )
        )
        if clash is not None and clash != rate_id:
            raise WealthError("E_LOAN_RATE_DATE", field="effective_from")
        if rate_id is None:
            self._check_entries(session, m.LoanRatePeriod, loan_id)
        else:
            self._entry(session, m.LoanRatePeriod, loan_id, rate_id)

    def _check_event_entry(
        self, session: Session, loan_id: int, data: EventInput, event_id: int | None
    ) -> None:
        if data.on_date > plus_years(self._today(), 50):
            raise WealthError("E_LOAN_EVENT_DATE", field="on_date")
        clash = session.scalar(
            select(m.LoanEvent.id).where(
                m.LoanEvent.loan_id == loan_id,
                m.LoanEvent.on_date == data.on_date,
                m.LoanEvent.kind == m.LoanEventKind(data.kind),
            )
        )
        if clash is not None and clash != event_id:
            raise WealthError("E_LOAN_EVENT_CONFLICT")
        if event_id is None:
            self._check_entries(session, m.LoanEvent, loan_id)
        else:
            self._entry(session, m.LoanEvent, loan_id, event_id)
            if data.kind != "disbursement":
                _check_no_costs(session, event_id)

    @staticmethod
    def _rows(
        session: Session,
        model: type[m.LoanRatePeriod],
        loan_id: int,
        without: int | None,
    ) -> builtins.list[m.LoanRatePeriod]:
        rows = session.scalars(
            select(model).where(model.loan_id == loan_id).order_by(model.effective_from)
        )
        return [r for r in rows if r.id != without]

    def set_rate(
        self, loan_id: int, data: RateInput, actor: Actor, *, rate_id: int | None = None
    ) -> int:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            loan = self._loan(session, loan_id)
            self._check_rate_entry(session, loan_id, data, rate_id)
            if rate_id is None:
                row = m.LoanRatePeriod(loan_id=loan_id)
                session.add(row)
            else:
                row = self._entry(session, m.LoanRatePeriod, loan_id, rate_id)
            row.effective_from = data.effective_from
            row.kind, row.value_pct = m.LoanRateKind(data.kind), data.value_pct
            self._recompute(session, loan)
            return row.id

    @staticmethod
    def _entry[T: (m.LoanRatePeriod, m.LoanEvent)](
        session: Session, model: type[T], loan_id: int, entry_id: int
    ) -> T:
        row = session.get(model, entry_id)
        if row is None or row.loan_id != loan_id:
            raise WealthError("E_LOAN_NOT_FOUND")
        return row

    @staticmethod
    def _check_entries(
        session: Session, model: type[m.LoanRatePeriod] | type[m.LoanEvent], loan_id: int
    ) -> None:
        total = session.scalar(
            select(func.count()).select_from(model).where(model.loan_id == loan_id)
        )
        if (total or 0) >= LOAN_ENTRIES_MAX:
            raise WealthError("E_LOAN_ENTRIES_LIMIT")

    def delete_rate(self, loan_id: int, rate_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            loan = self._loan(session, loan_id)
            session.delete(self._entry(session, m.LoanRatePeriod, loan_id, rate_id))
            self._recompute(session, loan)

    def set_event(
        self, loan_id: int, data: EventInput, actor: Actor, *, event_id: int | None = None
    ) -> tuple[int, builtins.list[str]]:
        """(id of the event, warnings of the change)."""
        require_admin(actor)
        _check_event_shape(data)
        with acting_as(actor), self._factory.begin() as session:
            loan = self._loan(session, loan_id)
            self._check_event_entry(session, loan_id, data, event_id)
            if event_id is None:
                row = m.LoanEvent(loan_id=loan_id)
                session.add(row)
            else:
                row = self._entry(session, m.LoanEvent, loan_id, event_id)
            row.kind, row.on_date = m.LoanEventKind(data.kind), data.on_date
            row.amount, row.fee, row.periods = data.amount, data.fee, data.periods
            row.mode = None if data.mode is None else m.PrepaymentMode(data.mode)
            charge = _interest_charge(data)
            row.interest_charge = None if charge is None else m.InterestCharge(charge)
            warnings = self._recompute(session, loan)
            if event_id is not None:  # another kind of event was dismissed with other movements
                _forget_dismissed(session, loan_id, event_id, keep=data.kind)
            return row.id, warnings

    def delete_event(self, loan_id: int, event_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            loan = self._loan(session, loan_id)
            row = self._entry(session, m.LoanEvent, loan_id, event_id)
            _check_no_costs(session, event_id)
            session.delete(row)
            self._recompute(session, loan)
            _forget_dismissed(session, loan_id, event_id)

    def archive(self, loan_id: int, actor: Actor, *, archived: bool = True) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._loan(session, loan_id)
            if not archived:
                row.archived_at = None
            elif row.archived_at is None:
                row.archived_at = datetime.now().astimezone().isoformat(timespec="seconds")

    def delete(self, loan_id: int, actor: Actor) -> None:
        require_admin(actor)
        with acting_as(actor), self._factory.begin() as session:
            row = self._loan(session, loan_id)
            linked = session.scalar(
                select(m.LoanPaymentLink.id)
                .where(
                    m.LoanPaymentLink.loan_id == loan_id,
                    m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED,
                )
                .limit(1)
            )
            if linked is not None:
                raise WealthError("E_LOAN_HAS_LINKS")
            session.execute(delete(m.LoanPaymentLink).where(m.LoanPaymentLink.loan_id == loan_id))
            session.delete(row)
            forget_distinct(session)


def _reviews(schedule: Schedule) -> list[dict[str, Any]]:
    return [
        {"after_seq": r.after_seq, "date": r.on, "status": r.status, "rate": pct_text(r.rate)}
        for r in schedule.reviews
    ]


def _years(schedule: Schedule) -> list[dict[str, Any]]:
    return [
        {
            "year": y.year,
            "payments": money(y.payments),
            "interest": money(y.interest),
            "principal": money(y.principal),
            "prepaid": money(y.prepaid),
            "prepayment_fees": money(y.prepayment_fees),
        }
        for y in schedule.years
    ]
