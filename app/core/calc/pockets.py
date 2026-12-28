"""Pockets, legs and scope weights (SPEC 5.2).

A pocket is a position (account, instrument), a cash pocket (account, currency) or the results
pocket R_a of an account (value always 0). EXTERIOR is represented by `None`.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Literal, get_args

from app.core.calc.model import AccountInfo, InstrumentInfo
from app.core.calc.numeric import HUNDRED, ONE, ZERO
from app.core.types import (
    AssetClass,
    Money,
    Scope,
    ScopeKind,
    positions_scope,
    scope_account_ids,
    scope_positions,
)

PocketKind = Literal["pos", "cash", "res"]

ACCOUNT_SCOPES = frozenset(
    {
        ScopeKind.HOUSEHOLD,
        ScopeKind.ACCOUNT,
        ScopeKind.HOLDER,
        ScopeKind.INSTITUTION,
        ScopeKind.ACCOUNTS,
    }
)
_ASSET_CLASSES = frozenset(get_args(AssetClass))
_ACCOUNTS_REF = re.compile(r"[0-9]{1,12}(?:,[0-9]{1,12}){0,49}")
_POSITION_REF = r"[0-9]{1,12}:[0-9]{1,12}:(?:1|0\.[0-9]{1,28})"
_POSITIONS_REF = re.compile(rf"{_POSITION_REF}(?:,{_POSITION_REF}){{0,499}}")


@dataclass(frozen=True, slots=True)
class Pocket:
    kind: PocketKind
    account_id: int
    instrument_id: int | None = None  # positions only
    currency: str | None = None  # cash pockets only

    @staticmethod
    def position(account_id: int, instrument_id: int) -> Pocket:
        return Pocket("pos", account_id, instrument_id, None)

    @staticmethod
    def cash(account_id: int, currency: str) -> Pocket:
        return Pocket("cash", account_id, None, currency)

    @staticmethod
    def results(account_id: int) -> Pocket:
        return Pocket("res", account_id, None, None)

    def sort_key(self) -> tuple[int, str, int, str]:
        return (self.account_id, self.kind, self.instrument_id or 0, self.currency or "")


@dataclass(frozen=True, slots=True)
class Leg:
    """A transfer of value `value` (> 0, base currency) from `src` to `dst` on `on`."""

    on: date
    src: Pocket | None  # None = EXTERIOR
    dst: Pocket | None
    value: Money
    movement_id: int


@lru_cache(maxsize=256)
def _chosen(scope: Scope) -> Mapping[tuple[int, int], Decimal]:
    """The positions of a ``PORTFOLIO`` scope: asked for once per pocket, so read only once."""
    return scope_positions(scope)


def _canonical_positions(scope: Scope) -> bool:
    if not isinstance(scope.ref, str) or _POSITIONS_REF.fullmatch(scope.ref) is None:
        return False
    try:
        return positions_scope(_chosen(scope)) == scope  # one set of positions, one cache key
    except ValueError:  # a weight of 0
        return False


def validate_scope(scope: Scope) -> None:
    """Reject scopes whose `ref` does not match their kind."""
    kind, ref = scope.kind, scope.ref
    if kind == ScopeKind.HOUSEHOLD:
        ok = ref is None
    elif kind == ScopeKind.ASSET_CLASS:
        ok = isinstance(ref, str) and ref in _ASSET_CLASSES
    elif kind == ScopeKind.ACCOUNTS:
        ok = isinstance(ref, str) and _ACCOUNTS_REF.fullmatch(ref) is not None
        if ok:  # canonical: sorted and without repeats, so one set has one cache key
            ids = [int(x) for x in str(ref).split(",")]
            ok = ids == sorted(set(ids))
    elif kind == ScopeKind.PORTFOLIO:
        ok = _canonical_positions(scope)
    else:
        ok = isinstance(ref, int) and not isinstance(ref, bool)
    if not ok:
        raise ValueError(f"invalid scope ref for kind {kind}")


def account_weight(accounts: Mapping[int, AccountInfo], scope: Scope, account_id: int) -> Decimal:
    """Weight of every pocket of `account_id` in an account-based scope (SPEC 5.2)."""
    kind = scope.kind
    if kind == ScopeKind.HOUSEHOLD:
        return ONE
    if kind == ScopeKind.ACCOUNT:
        return ONE if account_id == scope.ref else ZERO
    if kind == ScopeKind.ACCOUNTS:
        return ONE if account_id in scope_account_ids(scope) else ZERO
    account = accounts.get(account_id)
    if account is None:
        return ZERO
    if kind == ScopeKind.HOLDER:
        share = account.shares.get(scope.ref) if isinstance(scope.ref, int) else None
        return ZERO if share is None else share / HUNDRED
    if kind == ScopeKind.INSTITUTION:
        return ONE if account.institution_id == scope.ref else ZERO
    raise ValueError(f"scope kind {kind} is not account-based")


def pocket_weight(
    accounts: Mapping[int, AccountInfo],
    instruments: Mapping[int, InstrumentInfo],
    scope: Scope,
    pocket: Pocket | None,
) -> Decimal:
    """w(pocket) in `scope`; EXTERIOR (None) always 0 (SPEC 5.2)."""
    if pocket is None:
        return ZERO
    if scope.kind in ACCOUNT_SCOPES:
        return account_weight(accounts, scope, pocket.account_id)
    if scope.kind == ScopeKind.INSTRUMENT:
        return ONE if pocket.kind == "pos" and pocket.instrument_id == scope.ref else ZERO
    if scope.kind == ScopeKind.PORTFOLIO:
        if pocket.kind != "pos" or pocket.instrument_id is None:
            return ZERO
        return _chosen(scope).get((pocket.account_id, pocket.instrument_id), ZERO)
    # ASSET_CLASS
    if scope.ref == "cash":
        return ONE if pocket.kind in ("cash", "res") else ZERO
    if pocket.kind != "pos" or pocket.instrument_id is None:
        return ZERO
    instrument = instruments.get(pocket.instrument_id)
    return ONE if instrument is not None and instrument.asset_class == scope.ref else ZERO
