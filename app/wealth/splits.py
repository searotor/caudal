"""The applied loan payment links as `LoanSplit`, for every consumer of income and expenses
(SPEC 5.10). No other service is imported here: the loaders of `cashflow` use it."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy import ColumnElement, NotNullable, and_, select
from sqlalchemy.orm import Session

from app.core.calc.model import LoanSplit
from app.core.types import MovementType
from app.db import models as m

LOAN_INTEREST_KEY = "expense.loan_interest"
BANK_FEES_KEY = "expense.bank_fees"
# 0.1.0.dev13: the net interest of a deposit counts here (the initial «Intereses de cuentas»).
DEPOSIT_INTEREST_KEY = "income.interest"


@dataclass(frozen=True)
class Splits:
    by_movement: dict[int, LoanSplit]
    amounts: dict[int, Decimal]  # |amount| of each linked movement, in its currency
    loan_of: dict[int, int]  # movement_id -> loan_id
    interest_category: int
    fees_category: int
    deposit_of: dict[int, int] = field(default_factory=dict)  # closing movement -> deposit

    @property
    def loans(self) -> frozenset[int]:
        """The movements linked to a loan (not the closing entries of deposits)."""
        return frozenset(self.loan_of)

    def counted(self, movement_id: int, categories: set[int] | None) -> Decimal | None:
        """The part of a linked charge that counts (negative), in the movement currency, within
        `categories` (all of them if None). None if the movement is not linked."""
        split = self.by_movement.get(movement_id)
        if split is None:
            return None
        total = Decimal(0)
        interest_category = split.interest_category or self.interest_category
        if categories is None or interest_category in categories:
            total += split.interest
        if categories is None or self.fees_category in categories:
            total += split.fee
        return total if split.interest_category is not None else -total


def applied_condition() -> ColumnElement[bool]:
    return and_(m.LoanPaymentLink.status == m.LoanLinkStatus.APPLIED)


def withheld_amounts(session: Session, loan_ids: Collection[int]) -> dict[int, dict[int, Decimal]]:
    """What the bank kept of each disbursement (SPEC 16.3.13): loan -> id of the event (0: the
    initial one) -> the sum of its expenses."""
    out: dict[int, dict[int, Decimal]] = {}
    for loan_id, event_id, amount in session.execute(
        select(m.LoanCost.loan_id, m.LoanCost.disbursement_id, m.LoanCost.amount).where(
            m.LoanCost.paid == m.LoanCostPaid.WITHHELD, m.LoanCost.loan_id.in_(loan_ids)
        )
    ):
        of_loan = out.setdefault(loan_id, {})
        of_loan[event_id or 0] = of_loan.get(event_id or 0, Decimal(0)) + amount
    return out


def load_splits(session: Session) -> Splits:
    """The links whose stored split still adds up to the amount of their movement."""
    keys = dict(
        (key, cid)
        for cid, key in session.execute(
            select(m.Category.id, m.Category.system_key).where(
                m.Category.system_key.in_([LOAN_INTEREST_KEY, BANK_FEES_KEY, DEPOSIT_INTEREST_KEY])
            )
        )
    )
    by_movement: dict[int, LoanSplit] = {}
    amounts: dict[int, Decimal] = {}
    loan_of: dict[int, int] = {}
    rows = session.execute(
        select(
            m.LoanPaymentLink.movement_id,
            m.LoanPaymentLink.loan_id,
            m.LoanPaymentLink.kind,
            m.LoanPaymentLink.principal,
            m.LoanPaymentLink.interest,
            m.LoanPaymentLink.fee,
            m.Movement.amount,
        )
        .join(m.Movement, m.Movement.id == m.LoanPaymentLink.movement_id)
        .where(applied_condition())
    )
    for movement_id, loan_id, kind, principal, interest, fee, amount in rows:
        if principal is None or interest is None or fee is None:
            continue
        # the entry of a disbursement is what was owed less what the bank kept of it (16.3.13);
        # any other link is of a charge
        entry = kind is m.LoanDueKind.DISBURSEMENT
        if (principal - fee if entry else principal + interest + fee) != abs(amount):
            continue
        if amount == 0 or (amount > 0) != entry:
            continue
        by_movement[movement_id] = LoanSplit(principal, interest, fee)
        amounts[movement_id] = abs(amount)
        loan_of[movement_id] = loan_id
    deposit_of: dict[int, int] = {}
    interest_category = keys.get(DEPOSIT_INTEREST_KEY)
    if interest_category is not None:
        closed = session.execute(
            select(
                m.Deposit.id,
                NotNullable(m.Deposit.close_movement_id),
                m.Deposit.principal,
                m.Movement.amount,
            )
            .join(m.Movement, m.Movement.id == m.Deposit.close_movement_id)
            .where(m.Movement.type == MovementType.CONTRIBUTION)
        )
        for deposit_id, movement_id, deposited, amount in closed:
            if amount < deposited or movement_id in by_movement:
                continue
            by_movement[movement_id] = LoanSplit(
                deposited, amount - deposited, Decimal(0), interest_category
            )
            amounts[movement_id] = amount
            deposit_of[movement_id] = deposit_id
    return Splits(
        by_movement,
        amounts,
        loan_of,
        keys.get(LOAN_INTEREST_KEY, 0),
        keys.get(BANK_FEES_KEY, 0),
        deposit_of,
    )
