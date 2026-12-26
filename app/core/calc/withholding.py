"""What an institution withholds when it pays an income (pure; Decimal only).

A schedule is a list of brackets (from this amount, this rate) applied progressively, counted
either per payment or over what one institution paid in the calendar year. Only what is withheld
at source: nothing here computes a tax return.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final, Literal

from app.core.calc.numeric import calc_context, q

# A withholding is the usual one if it differs from the expected by at most two cents or half a
# point of the income, whichever is larger (cents are rounded on small interests).
TOLERANCE_MIN: Final = Decimal("0.02")
TOLERANCE_POINTS: Final = Decimal("0.5")
HALF_CENT: Final = Decimal("0.005")


@dataclass(frozen=True)
class Bracket:
    from_amount: Decimal
    rate_pct: Decimal


@dataclass(frozen=True)
class Schedule:
    effective_from: date
    brackets: tuple[Bracket, ...]  # by from_amount, the first one at 0
    basis: Literal["payment", "year"] = "payment"
    withholds: bool = True


def in_force(schedules: Sequence[Schedule], on: date) -> Schedule | None:
    """The schedule with the latest `effective_from` that is not after `on`."""
    found = [s for s in schedules if s.effective_from <= on]
    return max(found, key=lambda s: s.effective_from) if found else None


def _tax_up_to(brackets: Sequence[Bracket], total: Decimal) -> Decimal:
    tax = Decimal(0)
    ordered = sorted(brackets, key=lambda b: b.from_amount)
    for i, b in enumerate(ordered):
        top = ordered[i + 1].from_amount if i + 1 < len(ordered) else total
        band = min(total, top) - b.from_amount
        if band > 0:
            tax += band * b.rate_pct / 100
    return tax


def exact_tax(schedule: Schedule, amount: Decimal, prior: Decimal = Decimal(0)) -> Decimal:
    """The withholding expected on a payment of `amount` (gross), not rounded. `prior` is what
    the same institution had already paid that year; it counts only for a yearly schedule."""
    if not schedule.withholds or amount <= 0:
        return Decimal(0)
    with calc_context():
        before = prior if schedule.basis == "year" else Decimal(0)
        return _tax_up_to(schedule.brackets, before + amount) - _tax_up_to(
            schedule.brackets, before
        )


def expected_tax(schedule: Schedule, amount: Decimal, prior: Decimal = Decimal(0)) -> Decimal:
    """`exact_tax` rounded to cents."""
    with calc_context():
        return q(exact_tax(schedule, amount, prior), 2)


def single_rate(schedule: Schedule) -> Decimal | None:
    """The one percentage of the schedule; None if it has several brackets."""
    if not schedule.withholds:
        return Decimal(0)
    return schedule.brackets[0].rate_pct if len(schedule.brackets) == 1 else None


def agrees(tax: Decimal, exact: Decimal, rate: Decimal = Decimal(1)) -> bool:
    """Whether a withholding is the exact one but for the rounding to cents, up or down: they
    differ by half a cent at most. `rate` is the exchange rate of both amounts, whose cents were
    rounded in the currency of the account."""
    with calc_context():
        return abs(tax - exact) <= HALF_CENT * max(Decimal(1), rate)


def is_usual(tax: Decimal, expected: Decimal, amount: Decimal) -> bool:
    with calc_context():
        return abs(tax - expected) <= max(TOLERANCE_MIN, amount * TOLERANCE_POINTS / 100)
