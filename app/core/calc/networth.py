"""Debt allocation between assets and net worth (SPEC 5.13.6, 8.4 quater): pure.

Assets and loans are **not** pockets of the engine: PN(d) = V_household(d) + Σ_a V_a(d) −
Σ_l D_l(d) is computed here, apart, from the household value of 5.3, the asset values of 5.13.1
and the outstanding principal of 5.13.4. Amounts in another currency are converted with the rate
on or before `on` (4.2) and quantized to cents; sums are exact.

The money of the advances to justify (16.3.10) is taken off, or added when it is owed to the user.

Import `app.core.calc.networth`.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Final

from app.core.calc.assets import AssetInfo
from app.core.calc.model import ASSET_CLASSES, AssetClassW, FxMissing, FxSeries, LoanError
from app.core.calc.numeric import HUNDRED, ZERO, in_calc_context
from app.core.types import Money, Pct

NW_QUANTUM: Final = Decimal("0.01")
LTV_QUANTUM: Final = Decimal("0.01")


@dataclass(frozen=True)
class LoanAssetShare:
    loan_id: int
    asset_id: int
    share: Pct | None  # None = in proportion to the value


@dataclass(frozen=True)
class AssetPosition:
    asset_id: int
    value_base: Money
    debt_base: Money
    equity_base: Money
    ltv: Decimal | None  # debt / value in %, 2 decimals; None if the value is 0
    over_value: bool  # W_ASSET_DEBT_OVER_VALUE (debt > value)


@dataclass(frozen=True)
class NetWorthPoint:
    on: date
    financial: Money  # V_household (5.3)
    assets_by_class: Mapping[AssetClassW, Money]
    debts: Money  # ≥ 0
    net: Money  # financial + Σ assets − debts − advances
    advances: Money = ZERO  # pending of the advances: > 0 money of others, < 0 owed to the user


def q2(value: Decimal) -> Money:
    return value.quantize(NW_QUANTUM)


def to_base(amount: Money, currency: str, base_currency: str, fx: FxSeries, on: date) -> Money:
    """`amount` in the base currency with the rate on or before `on`, in cents. Raises
    `FxMissing` with a closed code."""
    if currency == base_currency or amount == 0:
        return amount  # nothing to convert: no rate needed
    try:
        _, rate = fx.to_base(currency, on)
    except FxMissing:
        raise FxMissing(f"E_FX_MISSING on={on.isoformat()}") from None
    return q2(amount * rate)


@in_calc_context
def allocate_debt(
    debt: Money, shares: Sequence[LoanAssetShare], values: Mapping[int, Money]
) -> Mapping[int, Money]:
    """Debt of one loan by asset (SPEC 5.13.6), in the loan currency; Σ = debt exactly.

    All rows with `share` (w = share / 100, summing 100) or none (w = V_a / Σ V_b, equal parts if
    Σ = 0; `values` in any common currency). Every asset but the last by id gets q(D × w); the
    last one gets the rest. Mixed rows or shares not summing 100 raise `E_LOAN_ASSET_SHARES`.
    """
    if not shares:
        return {}
    ordered = sorted(shares, key=lambda x: x.asset_id)
    if len({x.asset_id for x in ordered}) != len(ordered) or len({x.loan_id for x in ordered}) != 1:
        raise LoanError("E_LOAN_ASSET_SHARES")
    with_share = [x for x in ordered if x.share is not None]
    weights: list[Decimal]
    if len(with_share) == len(ordered):
        pcts = [x.share for x in ordered if x.share is not None]
        if sum(pcts, ZERO) != HUNDRED or any(p <= 0 for p in pcts):
            raise LoanError("E_LOAN_ASSET_SHARES")
        weights = [p / HUNDRED for p in pcts]
    elif with_share:
        raise LoanError("E_LOAN_ASSET_SHARES")
    else:
        vals = [values.get(x.asset_id, ZERO) for x in ordered]
        total = sum(vals, ZERO)
        if total > 0:
            weights = [v / total for v in vals]
        else:
            weights = [Decimal(1) / Decimal(len(ordered))] * len(ordered)
    out: dict[int, Money] = {}
    given = ZERO
    for x, w in zip(ordered[:-1], weights[:-1], strict=True):
        part = q2(debt * w)
        out[x.asset_id] = part
        given += part
    out[ordered[-1].asset_id] = debt - given
    return out


@in_calc_context
def net_worth(
    on: date,
    financial: Money,
    asset_values: Mapping[int, tuple[AssetInfo, Money]],
    loan_debts: Mapping[int, tuple[str, Money]],  # loan_id → (currency, D)
    base_currency: str,
    fx: FxSeries,
    advances: Money = ZERO,
) -> NetWorthPoint:
    """PN(d) of the household (SPEC 5.13.6). Raises `FxMissing`."""
    by_class: dict[AssetClassW, Money] = {c: ZERO for c in ASSET_CLASSES}
    for info, value in asset_values.values():
        by_class[info.asset_class] += to_base(value, info.currency, base_currency, fx, on)
    debts = ZERO
    for currency, debt in loan_debts.values():
        debts += to_base(debt, currency, base_currency, fx, on)
    net = financial + sum(by_class.values(), ZERO) - debts - advances
    return NetWorthPoint(on, financial, by_class, debts, net, advances)


@in_calc_context
def holder_net_worth(
    on: date,
    holder_id: int,
    financial_h: Money,
    asset_values: Mapping[int, tuple[AssetInfo, Money]],
    loan_debts: Mapping[int, tuple[str, Money]],
    loan_holders: Mapping[int, Mapping[int, Pct]],  # loan_id → holder_id → share_pct
    base_currency: str,
    fx: FxSeries,
    advances_h: Money = ZERO,
) -> Money:
    """V_h(d) + Σ_a share(a, h)/100 × V_a(d) − Σ_l share(l, h)/100 × D_l(d) (SPEC 5.13.6), minus
    what is pending of the advances in their accounts (`advances_h`). An asset or loan without
    holders counts only in the household. Not quantized."""
    total = financial_h - advances_h
    for info, value in asset_values.values():
        share = info.shares.get(holder_id)
        if share:
            total += share / HUNDRED * to_base(value, info.currency, base_currency, fx, on)
    for loan_id, (currency, debt) in loan_debts.items():
        share = loan_holders.get(loan_id, {}).get(holder_id)
        if share:
            total -= share / HUNDRED * to_base(debt, currency, base_currency, fx, on)
    return total


@in_calc_context
def asset_positions(
    on: date,
    asset_values: Mapping[int, tuple[AssetInfo, Money]],
    loan_debts: Mapping[int, tuple[str, Money]],
    base_currency: str,
    fx: FxSeries,
    shares: Sequence[LoanAssetShare],
) -> list[AssetPosition]:
    """Value, associated debt, equity and LTV of each asset (SPEC 5.13.6), in base currency,
    ordered by asset id. The debt of each loan is allocated in its currency (`allocate_debt`,
    weights by the values in base) and then converted."""
    values_base = {
        aid: to_base(value, info.currency, base_currency, fx, on)
        for aid, (info, value) in asset_values.items()
    }
    by_loan: dict[int, list[LoanAssetShare]] = defaultdict(list)
    for x in shares:
        by_loan[x.loan_id].append(x)
    debt_base: dict[int, Money] = defaultdict(lambda: ZERO)
    for loan_id, rows in sorted(by_loan.items()):
        found = loan_debts.get(loan_id)
        if found is None:
            continue
        currency, debt = found
        for aid, part in allocate_debt(debt, rows, values_base).items():
            debt_base[aid] += to_base(part, currency, base_currency, fx, on)
    out: list[AssetPosition] = []
    for aid in sorted(values_base):
        value = values_base[aid]
        debt = debt_base.get(aid, ZERO)
        ltv = (debt / value * HUNDRED).quantize(LTV_QUANTUM) if value != 0 else None
        out.append(AssetPosition(aid, value, debt, value - debt, ltv, debt > value))
    return out


__all__ = [
    "AssetPosition",
    "LoanAssetShare",
    "NetWorthPoint",
    "allocate_debt",
    "asset_positions",
    "holder_net_worth",
    "net_worth",
    "to_base",
]
