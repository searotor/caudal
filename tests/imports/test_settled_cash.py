"""The preview notice of SPEC 6.6.3: buys and sells of a file paid from a settlement account.

Invented accounts and dates; only counts and dates leave the function."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.core.types import MovementType
from app.db import models as m
from app.imports.assemble import Item
from app.imports.match_preview import AcceptedMatch, MatchPlan
from app.imports.matching import MatchKey
from app.imports.service import _settled_cash
from app.imports.types import ParsedMovement, SettledCash, SourceRef
from tests.imports.service_support import Env, make_env


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    yield from make_env(tmp_path)


def item(row: int, account: int | None, kind: MovementType, on: str, status: str = "ok") -> Item:
    parsed = ParsedMovement(
        ref=SourceRef(0, row, None), account_ref=None, type=kind,
        trade_date=date.fromisoformat(on), value_date=None, instrument=None, units=Decimal(1),
        price=Decimal(10), amount=Decimal(-10), currency="EUR", amount_base=None, fee=None,
        tax=None, description=None, counterparty=None, external_id=None, transfer_ref=None,
        dedupe_key=f"k{row}",
    )  # fmt: skip
    it = Item(0, row, None, (status, None, None), parsed, None, False, False, None)
    it.status = status
    it.account_id = account
    return it


def test_only_ok_buys_and_sells_of_settled_accounts(env: Env) -> None:
    with env.factory.begin() as s:
        inst = m.Institution(name="Banco Inventado")
        s.add(inst)
        s.flush()

        def account(name: str, kind: m.AccountType, cash: bool, **kw: int) -> int:
            row = m.Account(
                institution_id=inst.id, name=name, type=kind, currency="EUR",
                cash_tracking=cash, counts_as_liquidity=cash, **kw,
            )  # fmt: skip
            s.add(row)
            s.flush()
            return int(row.id)

        cash = account("Corriente", m.AccountType.CURRENT, True)
        settled = account("Fondos", m.AccountType.FUND_ACCOUNT, False, settlement_account_id=cash)
        alone = account("Otra", m.AccountType.FUND_ACCOUNT, False)
    items = [
        item(1, settled, MovementType.BUY, "2025-06-02"),
        item(2, settled, MovementType.SELL, "2025-12-15"),
        item(3, settled, MovementType.BUY, "2024-01-01", status="duplicate"),
        item(4, settled, MovementType.DIVIDEND, "2023-05-05"),
        item(5, alone, MovementType.BUY, "2025-07-07"),
        item(6, None, MovementType.BUY, "2025-07-08"),
    ]
    plan = MatchPlan(accepted=[AcceptedMatch(MatchKey("charge", items[1].ref, 7), "ignore", 0)])
    with env.factory() as s:
        got = _settled_cash(s, items, None)
        assert _settled_cash(s, [], None) == []
        decided = _settled_cash(s, items, plan)  # the sale's charge is accepted: not counted
        none_left = _settled_cash(
            s,
            items[:2],
            MatchPlan(
                accepted=[
                    *plan.accepted,
                    AcceptedMatch(MatchKey("charge", items[0].ref, 8), "link", 1),
                ]
            ),
        )
    assert got == [SettledCash(settled, cash, 2, date(2025, 6, 2), date(2025, 12, 15))]
    assert decided == [SettledCash(settled, cash, 1, date(2025, 6, 2), date(2025, 6, 2))]
    assert none_left == []
