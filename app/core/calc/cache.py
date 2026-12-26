"""Rows of the derived caches `daily_account_value` and `daily_flow` (SPEC 4.2, 5.9).

Pure functions: `app/db` persists the rows (quantizing `value_base`/`cost_base` to the money
scale on write) and rebuilds the series of account-based scopes from them with
`points_from_cache`. Amounts are returned unrounded so that the property test can compare the
cache with the on-the-fly computation exactly.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.core.calc.engine import Calculator
from app.core.calc.model import AccountInfo, DailyPoint
from app.core.calc.numeric import ZERO, days, in_calc_context, some
from app.core.calc.pockets import ACCOUNT_SCOPES, account_weight, validate_scope
from app.core.types import Money, Scope, ScopeKind


@dataclass(frozen=True, slots=True)
class AccountDayRow:
    """One `daily_account_value` row."""

    account_id: int
    on_date: date
    value_base: Money
    cost_base: Money
    flags: int


@dataclass(frozen=True, slots=True)
class FlowRow:
    """One `daily_flow` row; `None` = EXTERIOR; `value_base` > 0."""

    on_date: date
    from_account_id: int | None
    to_account_id: int | None
    value_base: Money


@in_calc_context
def account_day_rows(
    calc: Calculator, start: date, end: date, account_ids: Iterable[int] | None = None
) -> list[AccountDayRow]:
    """Value, cost and flags per account and day in [start, end].

    Rows start at the account's first activity: a missing row means value 0 and no flags.
    """
    ids = calc.account_ids() if account_ids is None else sorted(set(account_ids))
    ranges: dict[int, tuple[date, date]] = {}
    for account_id in ids:
        first = calc.first_activity(account_id)
        if first is not None and max(start, first) <= end:
            ranges[account_id] = (max(start, first), end)
    return account_rows_in(calc, ranges)


@in_calc_context
def account_rows_in(
    calc: Calculator, ranges: Mapping[int, tuple[date, date]]
) -> list[AccountDayRow]:
    """Rows of each account for its own [start, end], valued pocket by pocket (never from a
    cache already installed in `calc`)."""
    rows: list[AccountDayRow] = []
    for account_id, (start, end) in sorted(ranges.items()):
        scope = Scope(ScopeKind.ACCOUNT, account_id)
        for point in calc.valued_daily(scope, start, end):
            rows.append(AccountDayRow(account_id, point.on, point.value, point.cost, point.flags))
    return rows


@in_calc_context
def flow_rows(calc: Calculator, start: date, end: date) -> list[FlowRow]:
    """Inter-account and EXTERIOR transfers aggregated per day and counterparty pair.

    Transfers between pockets of the same account are not stored (SPEC 4.2).
    """
    rows: list[FlowRow] = []
    for d in days(start, end):
        totals: dict[tuple[int | None, int | None], Money] = defaultdict(lambda: ZERO)
        for leg in calc.legs_on(d):
            src = None if leg.src is None else leg.src.account_id
            dst = None if leg.dst is None else leg.dst.account_id
            if src != dst:
                totals[(src, dst)] += leg.value
        for (src, dst), value in sorted(
            totals.items(), key=lambda kv: (kv[0][0] or 0, kv[0][1] or 0)
        ):
            rows.append(FlowRow(d, src, dst, value))
    return rows


def _check_account_scope(scope: Scope) -> None:
    validate_scope(scope)
    if scope.kind not in ACCOUNT_SCOPES:
        raise ValueError("cache series only exist for household, account, holder, institution")


@in_calc_context
def value_from_cache(
    accounts: Mapping[int, AccountInfo],
    scope: Scope,
    value_rows: Iterable[AccountDayRow],
    on: date,
) -> Money:
    """V_S at the close of `on` = sum of w(account) x value_base (SPEC 5.9)."""
    _check_account_scope(scope)
    return sum(
        (
            account_weight(accounts, scope, r.account_id) * r.value_base
            for r in value_rows
            if r.on_date == on
        ),
        ZERO,
    )


@in_calc_context
def points_from_cache(
    accounts: Mapping[int, AccountInfo],
    scope: Scope,
    value_rows: Iterable[AccountDayRow],
    flows: Iterable[FlowRow],
    start: date,
    end: date,
) -> list[DailyPoint]:
    """DailyPoint series of an account-based scope rebuilt from the cache rows.

    Value and cost are weighted sums; flows are taken by counterparty,
    f = (w(to) - w(from)) x value_base, never as per-account inflows and outflows (SPEC 5.2).
    Flags are the OR of the rows of accounts with weight != 0.
    """
    _check_account_scope(scope)
    weights: dict[int | None, Decimal] = {None: ZERO}

    def weight(account_id: int | None) -> Decimal:
        w = weights.get(account_id)
        if w is None:
            w = account_weight(accounts, scope, some(account_id))
            weights[account_id] = w
        return w

    state: dict[date, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    flags: dict[date, int] = defaultdict(int)
    for r in value_rows:
        if start <= r.on_date <= end:
            w = weight(r.account_id)
            if w != 0:
                s = state[r.on_date]
                s[0] += w * r.value_base
                s[1] += w * r.cost_base
                flags[r.on_date] |= r.flags
    io: dict[date, list[Decimal]] = defaultdict(lambda: [ZERO, ZERO])
    for f in flows:
        if start <= f.on_date <= end:
            net = (weight(f.to_account_id) - weight(f.from_account_id)) * f.value_base
            if net > 0:
                io[f.on_date][0] += net
            elif net < 0:
                io[f.on_date][1] += net
    out: list[DailyPoint] = []
    for d in days(start, end):
        value, cost = state.get(d, (ZERO, ZERO))
        inflow, outflow = io.get(d, (ZERO, ZERO))
        out.append(DailyPoint(d, value, inflow, outflow, cost, flags.get(d, 0)))
    return out
