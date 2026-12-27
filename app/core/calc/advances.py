"""Advances to justify (SPEC 16.3.10): money of someone else that goes through the accounts of the
user, or money the user paid for someone else. Pure functions.

With signed amounts and `own` the part of each movement that is the user's:

    pending(D) = Σ (amount − own) of the movements with value date ≤ D

Above 0, the user holds money of others (it is taken off the net worth); below 0, it is owed to
them (it is added). Nothing is rounded here.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date

from app.core.calc.model import CashflowRow, CountedRow, FxMissing, FxSeries
from app.core.calc.numeric import HUNDRED, MONEY_SCALE, ZERO, in_calc_context, q
from app.core.types import Money, Pct


@dataclass(frozen=True)
class AdvanceItemRow:
    movement_id: int
    advance_id: int
    account_id: int | None  # where its money is; None = in no account of the net worth
    on: date  # value date
    currency: str
    amount: Money  # signed, as in `movement`
    typed: Money  # ≥ 0, the own part the user wrote
    closing: Money  # ≥ 0, the own part that closing the advance added

    @property
    def own(self) -> Money:
        """The own part with the sign of the movement, never above its amount (which may have
        been corrected after the part was written)."""
        part = min(self.typed + self.closing, abs(self.amount))
        return -part if self.amount < 0 else part

    @property
    def foreign(self) -> Money:
        return self.amount - self.own


@dataclass(frozen=True)
class AdvanceShare:
    """What a movement of an advance counts for in income and expenses, in its currency."""

    advance_id: int
    amount: Money  # signed
    own: Money  # with the sign of `amount`; 0 = nothing of it is the user's


@in_calc_context
def pending(items: Sequence[AdvanceItemRow], on: date) -> Money:
    """What is left of one advance on `on`, in its currency."""
    return sum((x.foreign for x in items if x.on <= on), ZERO)


@in_calc_context
def absorb(items: Sequence[AdvanceItemRow], pending: Money) -> dict[int, Money]:
    """«I take it on»: movement id → what its own part grows, without sign, so that `pending`
    becomes 0. From the most recent movement of the sign that is left over, going back while it
    is not enough."""
    left = abs(pending)
    out: dict[int, Money] = {}
    for x in sorted(items, key=lambda x: (x.on, x.movement_id), reverse=True):
        if left == 0:
            break
        if x.foreign == 0 or (x.foreign > 0) != (pending > 0):
            continue
        part = min(left, abs(x.foreign))
        out[x.movement_id] = part
        left -= part
    return out


@in_calc_context
def pending_by_currency(
    items: Sequence[AdvanceItemRow],
    on: date,
    holder: int | None = None,
    shares: Mapping[int, Mapping[int, Pct]] | None = None,
) -> dict[str, Money]:
    """What is left on `on` in the accounts of the net worth: of the household or, with `holder`,
    of that holder by the percentage of the account of each movement."""
    out: dict[str, Money] = defaultdict(lambda: ZERO)
    for x in items:
        if x.account_id is None or x.on > on:
            continue
        value = x.foreign
        if holder is not None:
            share = (shares or {}).get(x.account_id, {}).get(holder)
            if not share:
                continue
            value = value * share / HUNDRED
        out[x.currency] += value
    return {c: v for c, v in out.items() if v != 0}


@in_calc_context
def foreign_cash(
    items: Sequence[AdvanceItemRow], on: date, accounts: Collection[int]
) -> dict[str, Money]:
    """The money of others inside `accounts` (the liquid ones) on `on`. One advance never pays
    for another, and what is owed to the user is not added: it is not there yet. Of an advance
    that goes through other accounts too, never more than what is left of it."""
    totals: dict[int, Money] = defaultdict(lambda: ZERO)
    inside: dict[int, Money] = defaultdict(lambda: ZERO)
    currency: dict[int, str] = {}
    for x in items:
        if x.account_id is None or x.on > on:
            continue
        currency[x.advance_id] = x.currency
        totals[x.advance_id] += x.foreign
        if x.account_id in accounts:
            inside[x.advance_id] += x.foreign
    out: dict[str, Money] = defaultdict(lambda: ZERO)
    for advance, total in totals.items():
        held = min(total, inside[advance])
        if held > 0:
            out[currency[advance]] += held
    return dict(out)


@in_calc_context
def in_base(
    amounts: Mapping[str, Money], base_currency: str, fx: FxSeries, on: date
) -> tuple[Money, bool]:
    """(their sum in the base currency at the rates of `on`, whether one was left out for lack of
    a rate)."""
    total = ZERO
    missing = False
    for currency, amount in amounts.items():
        if currency == base_currency:
            total += amount
            continue
        try:
            total += amount * fx.to_base(currency, on)[1]
        except FxMissing:
            missing = True
    return total, missing


@in_calc_context
def own_part[R: (CashflowRow, CountedRow)](
    rows: Sequence[R], shares: Mapping[int, AdvanceShare]
) -> list[R]:
    """The rows of income and expenses with only the own part of the movements of an advance; one
    without own part is not there. The part in base is proportional and quantized like the amount
    it comes from."""
    out: list[R] = []
    for r in rows:
        share = None if r.movement_id is None else shares.get(r.movement_id)
        if share is None or share.own == share.amount:
            out.append(r)
            continue
        if share.own == 0:
            continue
        base = q(r.amount_base * share.own / share.amount, MONEY_SCALE)
        if isinstance(r, CountedRow):
            value = base if r.side == "income" else -base
            out.append(replace(r, amount=share.own, amount_base=base, value=value))
        else:
            out.append(replace(r, amount_base=base))
    return out


__all__ = [
    "AdvanceItemRow",
    "AdvanceShare",
    "absorb",
    "foreign_cash",
    "in_base",
    "own_part",
    "pending",
    "pending_by_currency",
]
