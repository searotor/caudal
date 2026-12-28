"""Common types shared by every module (SPEC 8.1)."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Final, Literal

Money = Decimal
Units = Decimal
Price = Decimal
Rate = Decimal
Pct = Decimal


class MovementType(StrEnum):
    CONTRIBUTION = "contribution"
    WITHDRAWAL = "withdrawal"
    BUY = "buy"
    SELL = "sell"
    TRANSFER_IN = "transfer_in"
    TRANSFER_OUT = "transfer_out"
    DIVIDEND = "dividend"
    INTEREST = "interest"
    FEE = "fee"
    TAX = "tax"
    ADJUSTMENT = "adjustment"
    SPLIT = "split"


# Largest term of a split ratio (SPEC 4.3): `split_from` and `split_to` are in 1..SPLIT_RATIO_MAX.
SPLIT_RATIO_MAX = 1_000_000
# 0.1.0.dev10: each bank dates its own side, so the entry of a cash transfer may be dated up to
# this many days before its exit (SPEC 4.2). The cash reaches the destination on the exit date.
CASH_PAIR_EARLY_DAYS: Final = 3


def split_proportions(rows: Iterable[tuple[date, int, int]]) -> dict[date, tuple[int, int] | None]:
    """The proportion of the splits of ONE instrument on each date, from the rows of all accounts.

    A split is an event of the instrument, stored once per account that holds it (SPEC 4.3). Rows
    of the same day with the same proportion (1:10 and 2:20 are the same) agree and give it in
    lowest terms; rows with different proportions are a conflict and give `None` for that date.
    Shared by the calculation engine and the price review, so both read the same event.
    """
    out: dict[date, tuple[int, int] | None] = {}
    for day, frm, to in rows:
        g = math.gcd(frm, to) or 1
        ratio = (frm // g, to // g)
        if day not in out:
            out[day] = ratio
        elif out[day] != ratio:
            out[day] = None
    return out


# Order of movement types within a day (SPEC 4.3). A split goes first: it takes effect at the
# opening of its ex-date, so every other movement of that day is already in post-split units.
MOVEMENT_DAY_ORDER: dict[MovementType, int] = {
    t: i
    for i, t in enumerate(
        (
            MovementType.SPLIT,
            MovementType.CONTRIBUTION,
            MovementType.TRANSFER_IN,
            MovementType.BUY,
            MovementType.DIVIDEND,
            MovementType.INTEREST,
            MovementType.ADJUSTMENT,
            MovementType.SELL,
            MovementType.TRANSFER_OUT,
            MovementType.FEE,
            MovementType.TAX,
            MovementType.WITHDRAWAL,
        )
    )
}


class ScopeKind(StrEnum):
    HOUSEHOLD = "household"
    ACCOUNT = "account"
    HOLDER = "holder"
    INSTITUTION = "institution"
    ASSET_CLASS = "asset_class"
    INSTRUMENT = "instrument"
    # A set of accounts, ``ref`` = their ids sorted and joined by commas ("2,7"): a portfolio
    # together with the cash account it is paid from (0.1.0.dev10). See ``accounts_scope``.
    ACCOUNTS = "accounts"
    # Chosen positions with their weight (SPEC 16.4.2). See ``positions_scope``.
    PORTFOLIO = "portfolio"


@dataclass(frozen=True, slots=True)
class Scope:
    kind: ScopeKind
    ref: int | str | None = None  # id; asset_class as str; None only for HOUSEHOLD


ACCOUNTS_SCOPE_MAX: Final = 50  # accounts in one ``ACCOUNTS`` scope


def accounts_scope(account_ids: Iterable[int]) -> Scope:
    """The scope of several accounts, with a canonical ``ref``."""
    ids = sorted(set(account_ids))
    if not ids:
        raise ValueError("an accounts scope needs at least one account")
    return Scope(ScopeKind.ACCOUNTS, ",".join(str(i) for i in ids))


def scope_account_ids(scope: Scope) -> frozenset[int]:
    """The ids of an ``ACCOUNTS`` scope."""
    return frozenset(int(x) for x in str(scope.ref).split(","))


POSITIONS_SCOPE_MAX: Final = 500  # positions in one ``PORTFOLIO`` scope


def positions_scope(weights: Mapping[tuple[int, int], Decimal]) -> Scope:
    """The scope of the positions (account, instrument) with a weight over 0 and up to 1, with a
    canonical ``ref``: "account:instrument:weight", sorted and joined by commas."""
    rows = sorted((a, i, w) for (a, i), w in weights.items())
    if not rows or len(rows) > POSITIONS_SCOPE_MAX:
        raise ValueError("a portfolio scope needs between 1 and 500 positions")
    if any(not 0 < w <= 1 for _, _, w in rows):
        raise ValueError("the weight of a position is over 0 and up to 1")
    return Scope(
        ScopeKind.PORTFOLIO, ",".join(f"{a}:{i}:{format(w.normalize(), 'f')}" for a, i, w in rows)
    )


def scope_positions(scope: Scope) -> dict[tuple[int, int], Decimal]:
    """The positions of a ``PORTFOLIO`` scope and their weights."""
    parts = (x.split(":") for x in str(scope.ref).split(","))
    return {(int(a), int(i)): Decimal(w) for a, i, w in parts}


class Role(StrEnum):
    ADMIN = "admin"
    VIEWER = "viewer"
    GUEST = "guest"


ROLE_RANK: dict[Role, int] = {Role.GUEST: 0, Role.VIEWER: 1, Role.ADMIN: 2}


@dataclass(frozen=True, slots=True)
class Actor:
    kind: Literal["user", "ha", "system"]
    id: str | None
    role: Role


SYSTEM_ACTOR = Actor(kind="system", id=None, role=Role.ADMIN)

AssetClass = Literal[
    "equity", "fixed_income", "money_market", "mixed", "real_estate", "commodity", "other", "cash"
]
InstrumentKind = Literal["fund", "etf", "etc", "stock", "bond", "pension_plan", "other"]
CategoryKind = Literal["income", "expense", "internal"]
