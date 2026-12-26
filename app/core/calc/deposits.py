"""Term deposits inside a cash account (0.1.0.dev13): which entry closes a deposit, and its
figures. Pure and bounded: no database, no logging, Decimal only.

The closing entry is one income of the same account and currency, near the maturity, of at
least the principal and at most the principal plus the interest the deposit could have earned
(with its rate if known, else a generous ceiling). An entry that fits two deposits, or a deposit
that fits two entries, is ambiguous: it is shown, never applied without a choice.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Final, Literal

from app.core.calc.numeric import MONEY_SCALE, calc_context, q

CLOSE_EARLY_DAYS: Final = 3  # an entry booked a few days before the maturity
CLOSE_LATE_DAYS: Final = 10  # or after it (weekends, holidays, late value dates)
# Without a rate: at most 10 % a year of the principal, which no deposit pays today.
CEILING_RATE_PCT: Final = Decimal(10)
CEILING_MARGIN: Final = Decimal("1.00")
CANDIDATES_MAX: Final = 5_000  # entries looked at in one call


@dataclass(frozen=True)
class DepositTerms:
    id: int
    account_id: int
    currency: str
    principal: Decimal
    opened_on: date
    matures_on: date
    rate_pct: Decimal | None = None


@dataclass(frozen=True)
class Entry:
    id: int
    account_id: int
    currency: str
    on: date
    amount: Decimal


@dataclass(frozen=True)
class CloseProposal:
    deposit_id: int
    status: Literal["proposal", "ambiguous"]
    entries: tuple[Entry, ...]  # by distance to the maturity, then id


def ceiling(d: DepositTerms, on: date) -> Decimal:
    """The largest closing entry that can be the deposit: principal + gross interest at its
    rate (or the 10 % ceiling) for the days from the opening to `on`, plus a margin."""
    with calc_context():
        days = max((on - d.opened_on).days, 1)
        rate = d.rate_pct if d.rate_pct is not None else CEILING_RATE_PCT
        interest = d.principal * rate / 100 * days / 365
        return q(d.principal + interest + CEILING_MARGIN, MONEY_SCALE)


def fits(d: DepositTerms, e: Entry) -> bool:
    if e.account_id != d.account_id or e.currency != d.currency or e.on <= d.opened_on:
        return False
    if not d.matures_on - timedelta(days=CLOSE_EARLY_DAYS) <= e.on:
        return False
    if e.on > d.matures_on + timedelta(days=CLOSE_LATE_DAYS):
        return False
    return d.principal <= e.amount <= ceiling(d, e.on)


def close_proposals(
    deposits: Sequence[DepositTerms], entries: Sequence[Entry]
) -> list[CloseProposal]:
    """One proposal per open deposit that some entry fits. `entries` must already leave out the
    movements of other deposits; at most `CANDIDATES_MAX` of them are looked at."""
    pool = list(entries)[:CANDIDATES_MAX]
    found: dict[int, list[Entry]] = {}
    users: dict[int, int] = {}
    for d in deposits:
        hits = [e for e in pool if fits(d, e)]
        if hits:
            hits.sort(key=lambda e: (abs((e.on - d.matures_on).days), e.id))
            found[d.id] = hits
            for e in hits:
                users[e.id] = users.get(e.id, 0) + 1
    out: list[CloseProposal] = []
    for d in deposits:
        chosen = found.get(d.id)
        if not chosen:
            continue
        unique = len(chosen) == 1 and users[chosen[0].id] == 1
        out.append(CloseProposal(d.id, "proposal" if unique else "ambiguous", tuple(chosen)))
    return out


@dataclass(frozen=True)
class DepositFigures:
    net: Decimal  # closing entry − principal
    withholding: Decimal
    gross: Decimal
    days: int
    annual_pct: Decimal | None  # net, simple, a 365-day year; None without days


def withholding(net: Decimal, gross: Decimal | None, pct: Decimal | None) -> Decimal:
    """The tax withheld on the interest: gross − net when the gross is known (never below 0),
    else from the percentage of the settings (net = gross × (1 − p)), else 0."""
    with calc_context():
        if net <= 0:
            return Decimal("0.00")
        if gross is not None:
            return q(max(gross - net, Decimal(0)), 2)
        if pct is not None and 0 < pct < 100:
            return q(net * pct / (100 - pct), 2)
        return Decimal("0.00")


def figures(
    principal: Decimal,
    closing: Decimal,
    opened_on: date,
    closed_on: date,
    gross: Decimal | None,
    pct: Decimal | None,
) -> DepositFigures:
    with calc_context():
        net = closing - principal
        tax = withholding(net, gross, pct)
        days = (closed_on - opened_on).days
        annual = q(net / principal * 365 / days * 100, 2) if days > 0 and principal > 0 else None
        return DepositFigures(net, tax, net + tax, days, annual)
