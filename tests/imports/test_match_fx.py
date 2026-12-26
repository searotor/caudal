"""A purchase in another currency than the line that paid it (SPEC 6.6): doubtful, chosen by the
administrator, restated in the currency of the line and fully undone. Invented data."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.db import models as m
from app.imports.matches import MatchService
from app.imports.matching import CashLeg, InvestmentOp, find_matches
from tests.imports.cashflow_support import add_movements
from tests.imports.service_support import ADMIN, Env

D = Decimal
ON = date(2025, 3, 10)


def op(converted: str = "-90.00", pocket: int | None = None) -> InvestmentOp:
    return InvestmentOp(
        1, 2, ON, D("-100"), "USD", pocket, pocket is None, (("EUR", D(converted)),)
    )


def leg(amount: str, currency: str = "EUR", ref: int = 2) -> CashLeg:
    return CashLeg(ref, 1, ON, D(amount), currency)


@pytest.mark.parametrize("amount", ["-90.00", "-91.80", "-88.20"])
def test_within_the_tolerance_it_is_offered_but_never_proposed(amount: str) -> None:
    found = find_matches([leg(amount)], [op()])
    assert found.proposals == []
    (only,) = found.ambiguous
    assert only.ref == 2 and only.candidates[0].doubtful and only.candidates[0].action == "link"


@pytest.mark.parametrize("amount", ["-91.81", "-88.19", "90.00", "-100.00"])
def test_outside_the_tolerance_or_the_sign_it_is_not_offered(amount: str) -> None:
    found = find_matches([leg(amount)], [op()])
    assert found.proposals == [] and found.ambiguous == []


def test_an_exact_line_in_the_currency_of_the_operation_wins() -> None:
    found = find_matches([leg("-90.00"), leg("-100", "USD", 3)], [op()])
    assert [p.key.second for p in found.proposals] == [3] and found.ambiguous == []


def book(env: Env) -> tuple[int, int, int, int]:
    """A current account in EUR, a fund account without cash, a USD buy and its EUR charge."""
    with env.factory.begin() as s:
        inst = m.Institution(name="Test Bank")
        s.add(inst)
        s.flush()
        cash = m.Account(
            institution_id=inst.id, name="C", type=m.AccountType.CURRENT, currency="EUR",
            cash_tracking=True, counts_as_liquidity=True,
        )  # fmt: skip
        fund = m.Account(
            institution_id=inst.id, name="F", type=m.AccountType.FUND_ACCOUNT, currency="EUR",
            cash_tracking=False, counts_as_liquidity=False,
        )  # fmt: skip
        ins = m.Instrument(
            name="Fondo Inventado", kind="fund", asset_class="equity", currency="USD",
            isin="QZ0000000017",
        )  # fmt: skip
        s.add_all([cash, fund, ins])
        s.add(m.FxRate(currency="USD", on_date=ON, per_eur=D("1.25"), source=m.FxSource.ECB))
        s.flush()
        ids = cash.id, fund.id, ins.id
    buy, line = add_movements(
        env,
        [
            {
                "account": ids[1], "type": "buy", "day": ON, "amount": "-100", "currency": "USD",
                "instrument_id": ids[2], "units": D(4), "fee": D(5),
            },
            {"account": ids[0], "type": "withdrawal", "day": ON, "amount": "-80.40"},
        ],
    )  # fmt: skip
    return ids[0], ids[1], buy, line


def fields(env: Env, movement_id: int) -> tuple[object, ...]:
    with env.factory() as s:
        row = s.get(m.Movement, movement_id)
        assert row is not None
        return (row.amount, row.currency, row.amount_base, row.fee, row.cash_account_id)


def test_apply_restates_the_operation_in_the_currency_of_the_line_and_undo_restores_it(
    env: Env,
) -> None:
    cash, _fund, buy, line = book(env)
    service = MatchService(env.factory, today=lambda: date(2025, 3, 31))
    window = {"start": date(2025, 3, 1), "end": date(2025, 3, 31)}
    assert service.page(ADMIN, section="proposals", **window).rows == []
    (row,) = service.page(ADMIN, section="ambiguous", **window).rows
    assert (row.key.first, row.key.second, row.action) == (buy, line, "link")
    before = fields(env, buy)
    match_id = service.apply(row.key, ADMIN, expected_action="link")
    # fee: 5 USD x (80.40 / 100) = 4.02 EUR
    assert fields(env, buy) == (D("-80.40"), "EUR", D("-80.40"), D("4.02"), cash)
    with env.factory() as s:
        assert s.get(m.Movement, line) is None
    service.undo(match_id, ADMIN)
    assert fields(env, buy) == before
