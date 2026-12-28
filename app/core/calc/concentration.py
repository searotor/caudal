"""How much depends on one thing (SPEC 16.4.3, report 7)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass

from app.core.calc.model import AccountInfo
from app.core.calc.numeric import HUNDRED, ZERO, in_calc_context
from app.core.types import Money, Pct


@dataclass(frozen=True, slots=True)
class Weight:
    key: str
    value: Money
    pct: Pct
    over: bool


@in_calc_context
def weights(values: Mapping[str, Money], limit_pct: Pct | None) -> list[Weight]:
    """Each one in the total, the largest first. `over` is above the limit, not at it."""
    total = sum(values.values(), ZERO)
    out: list[Weight] = []
    for key, value in sorted(values.items(), key=lambda x: (-x[1], x[0])):
        if value != 0 and total > 0:
            pct = value * HUNDRED / total
            out.append(Weight(key, value, pct, limit_pct is not None and pct > limit_pct))
    return out


@in_calc_context
def guaranteed_money(
    cash: Mapping[int, Money], accounts: Mapping[int, AccountInfo]
) -> dict[tuple[int, int], Money]:
    """The cash and deposits of each account shared out: (holder, institution) -> money. Cards and
    overdrawn accounts are debts: they neither count nor take off."""
    out: dict[tuple[int, int], Money] = defaultdict(lambda: ZERO)
    for account_id, money in cash.items():
        account = accounts[account_id]
        if money <= 0 or account.type == "credit_card":
            continue
        for holder_id, pct in account.shares.items():
            out[(holder_id, account.institution_id)] += money * pct / HUNDRED
    return dict(out)
