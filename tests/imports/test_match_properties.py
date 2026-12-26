"""Properties of applying and undoing matches on generated books (phase 7 criterion 3 c, d, e).

One database for the whole module; each example wipes the movements and builds an invented book
of four accounts (C and A with cash, F without, S settling on C), applies one pair that the
detector relates, and compares the ledger before and after."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import delete, select

from app.cashflow.service import CashflowService
from app.core.calc import Calculator
from app.core.types import Scope, ScopeKind
from app.db import models as m
from app.db.repository import SqlLedgerRepository
from app.imports.matches import MatchService
from app.imports.matching import MatchKey
from tests.imports.cashflow_support import add_movements
from tests.imports.match_support import stored_rows
from tests.imports.service_support import ADMIN, Env, make_env

D = Decimal
EXAMPLES = settings(
    max_examples=1000,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
FIRST = date(2025, 3, 1)
AMOUNTS = ["100", "250", "300"]
HOUSEHOLD = Scope(ScopeKind.HOUSEHOLD)


@dataclass
class Rig:
    env: Env
    ids: dict[str, int]
    svc: MatchService
    cash: CashflowService


@pytest.fixture(scope="module")
def rig(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Rig]:
    env = next(make_env(tmp_path_factory.mktemp("props")))
    with env.factory.begin() as s:
        inst = m.Institution(name="Test Bank")
        s.add(inst)
        s.flush()
        accounts: dict[str, m.Account] = {}
        for name, kind, cash in (
            ("C", m.AccountType.CURRENT, True),
            ("A", m.AccountType.SAVINGS, True),
            ("F", m.AccountType.FUND_ACCOUNT, False),
            ("S", m.AccountType.BROKERAGE, False),
        ):
            row = m.Account(
                institution_id=inst.id, name=name, type=kind, currency="EUR",
                cash_tracking=cash, counts_as_liquidity=cash,
            )  # fmt: skip
            s.add(row)
            s.flush()
            accounts[name] = row
        accounts["S"].settlement_account_id = accounts["C"].id
        fund = m.Instrument(
            isin="QZ0000000009", name="Qz Fund", kind="fund", asset_class="equity", currency="EUR"
        )
        s.add(fund)
        s.flush()
        ids = {name: row.id for name, row in accounts.items()} | {"fund": fund.id}
    today = date(2025, 5, 1)
    yield Rig(
        env, ids, MatchService(env.factory, today=lambda: today),
        CashflowService(env.factory, today=lambda: today),
    )  # fmt: skip
    env.engine.dispose()


def reset(rig: Rig) -> None:
    with rig.env.factory.begin() as s:
        s.execute(delete(m.MovementMatch))
        s.execute(delete(m.Movement))
        s.execute(delete(m.DailyAccountValue))
        s.execute(delete(m.DailyFlow))


@st.composite
def books(draw: st.DrawFn) -> dict[str, Any]:
    """A seed pair that the detector relates plus noise. ``kind``: transfer, link or ignore."""
    kind = draw(st.sampled_from(["transfer", "link", "ignore"]))
    amount = draw(st.sampled_from(AMOUNTS))
    day = draw(st.integers(0, 20))
    gap = draw(st.integers(0, 5))
    sell = draw(st.booleans())
    noise = draw(
        st.lists(
            st.tuples(
                st.sampled_from(["C", "A"]), st.sampled_from(AMOUNTS), st.booleans(),
                st.integers(0, 27),
            ),
            max_size=5,
        )
    )  # fmt: skip
    return {"kind": kind, "amount": amount, "day": day, "gap": gap, "sell": sell, "noise": noise}


def build(rig: Rig, book: dict[str, Any]) -> MatchKey:
    """Insert the book and return the key of the seed pair."""
    ids, kind = rig.ids, book["kind"]
    amount, day = D(book["amount"]), FIRST + timedelta(days=book["day"])
    later = day + timedelta(days=book["gap"])
    rows: list[dict[str, Any]] = []

    def leg(account: str, when: date, value: Decimal) -> dict[str, Any]:
        return {"account": ids[account], "day": when, "amount": value,
                "type": "contribution" if value > 0 else "withdrawal"}  # fmt: skip

    def op(account: str, when: date, value: Decimal) -> dict[str, Any]:
        return {"account": ids[account], "day": when, "amount": value,
                "type": "buy" if value < 0 else "sell", "instrument_id": ids["fund"],
                "units": D(10) if value < 0 else D(-10), "price": abs(value) / 10}  # fmt: skip

    for account, noise_amount, negative, offset in book["noise"]:
        value = D(noise_amount) * (-1 if negative else 1)
        rows.append(leg(account, FIRST + timedelta(days=offset), value))
    # the fund needs units before a sale: an earlier buy of the same fund, 40 days back
    rows.append(op("F", FIRST - timedelta(days=40), D(-5000)))
    rows.append(op("S", FIRST - timedelta(days=40), D(-5000)))
    if kind == "transfer":
        rows += [leg("C", day, -amount), leg("A", later, amount)]
    else:
        signed = amount if book["sell"] else -amount
        rows += [op("F" if kind == "link" else "S", day, signed), leg("C", later, signed)]
    created = add_movements(rig.env, rows)
    first, second = created[-2], created[-1]
    if kind == "transfer":
        return MatchKey("transfer", first, second)
    return MatchKey("charge", first, second)


def action_of(kind: str) -> Any:
    return {"transfer": None, "link": "link", "ignore": "ignore"}[kind]


@given(books())
@EXAMPLES
def test_apply_then_undo_leaves_every_column_as_it_was(rig: Rig, book: dict[str, Any]) -> None:
    reset(rig)
    key = build(rig, book)
    before = stored_rows(rig.env)
    match_id = rig.svc.apply(key, ADMIN, expected_action=action_of(book["kind"]))
    assert stored_rows(rig.env) != before  # something did change
    rig.svc.undo(match_id, ADMIN)
    assert stored_rows(rig.env) == before


def household(rig: Rig, days: list[date]) -> dict[date, Decimal]:
    ledger = SqlLedgerRepository(rig.env.factory).load(days[-1])
    calc = Calculator(ledger)
    return {d: calc.value(HOUSEHOLD, d) for d in days}


@given(books().filter(lambda b: b["kind"] != "ignore"))
@EXAMPLES
def test_a_transfer_or_a_link_only_moves_the_household_value_between_the_two_dates(
    rig: Rig, book: dict[str, Any]
) -> None:
    reset(rig)
    key = build(rig, book)
    days = [date(2025, 2, 25) + timedelta(days=n) for n in range(50)]
    before = household(rig, days)
    with rig.env.factory() as s:
        dates = sorted(
            s.scalars(
                select(m.Movement.trade_date).where(m.Movement.id.in_([key.first, key.second]))
            )
        )
    rig.svc.apply(key, ADMIN)
    after = household(rig, days)
    for day in days:
        if not dates[0] <= day < dates[-1]:
            assert after[day] == before[day]
    for month in (date(2025, 2, 1), date(2025, 3, 1), date(2025, 4, 1)):
        bridge = rig.cash.bridge(month, ADMIN)
        assert bridge.delta_value == bridge.savings + bridge.returns + bridge.other


@given(books().filter(lambda b: b["kind"] == "transfer" and b["day"] + b["gap"] <= 27))
@EXAMPLES
def test_a_transfer_in_one_month_keeps_the_savings_and_lowers_income_and_expense(
    rig: Rig, book: dict[str, Any]
) -> None:
    reset(rig)
    key = build(rig, book)
    march = date(2025, 3, 1)
    before = rig.cash.month(march, ADMIN).stats
    rig.svc.apply(key, ADMIN)
    after = rig.cash.month(march, ADMIN).stats
    value = D(book["amount"])
    assert after.savings == before.savings
    assert after.income == before.income - value
    assert after.expense == before.expense - value
