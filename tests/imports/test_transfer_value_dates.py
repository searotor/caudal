"""0.1.0.dev10: the sides of a cash transfer compared by trade and value dates, an entry dated a
few days before its exit, the specific reason of a refused pair and a withdrawal and a
contribution paired by hand as an applied match. Invented amounts and accounts."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from app.core.types import MovementType
from app.imports.manual import ManualMovements
from app.imports.matches import MatchError, MatchService
from app.imports.matching import CashLeg, find_matches, relation
from app.imports.rules import transfer_days
from tests.imports.service_support import ADMIN, Env
from tests.imports.test_manual import ids, mv, stored, svc  # noqa: F401 - fixtures

MT = MovementType
D = Decimal


def cash(ref: int, account: int, day: date, amount: str, value: date | None = None) -> CashLeg:
    return CashLeg(ref, account, day, D(amount), "EUR", value)


@pytest.mark.parametrize(
    ("out", "out_value", "inn", "in_value", "days"),
    [
        (date(2024, 5, 17), date(2024, 5, 16), date(2024, 5, 16), None, 0),  # the value date
        (date(2024, 5, 17), None, date(2024, 5, 16), None, 1),  # one day early
        (date(2024, 5, 17), None, date(2024, 5, 14), None, 3),
        (date(2024, 5, 17), None, date(2024, 5, 13), None, None),  # too early
        (date(2024, 5, 11), None, date(2024, 5, 16), None, 5),
        (
            date(2024, 5, 11),
            None,
            date(2024, 5, 17),
            date(2024, 5, 16),
            None,
        ),  # trade dates too far
        (date(2024, 5, 11), None, date(2024, 5, 18), None, None),
    ],
)
def test_transfer_days(
    out: date, out_value: date | None, inn: date, in_value: date | None, days: int | None
) -> None:
    assert transfer_days(out, out_value, inn, in_value, 5, 3) == days
    found = relation(cash(1, 1, out, "-1000", out_value), cash(2, 2, inn, "1000", in_value))
    early = days is not None and inn < out and inn != out_value
    # a proposal never takes an entry dated before its exit; a pair by hand may
    assert (None if found is None else found.days) == (None if early else days)


def test_a_proposal_with_the_entry_booked_a_day_before_the_exit() -> None:
    out = cash(1, 1, date(2024, 5, 17), "-1000", date(2024, 5, 16))
    inn = cash(2, 2, date(2024, 5, 16), "1000")
    result = find_matches([out, inn], [])
    assert [(p.key.first, p.key.second, p.days) for p in result.proposals] == [(1, 2, 0)]


def test_the_trade_dates_bound_a_pair_whatever_the_value_dates() -> None:
    # booked 11 days late but valued a day after the exit: the trade dates are too far apart
    late = (date(2024, 5, 11), None, date(2024, 5, 22), date(2024, 5, 12))
    assert transfer_days(*late, 5, 3) is None
    # booked 9 days early but with the value date of the exit: too early
    early = (date(2024, 5, 20), None, date(2024, 5, 11), date(2024, 5, 20))
    assert transfer_days(*early, 5, 3) is None
    out = cash(1, 1, date(2024, 5, 11), "-1000")
    inn = cash(2, 2, date(2024, 5, 14), "1000", date(2024, 5, 12))
    assert [p.days for p in find_matches([out, inn], []).proposals] == [1]


def test_pairing_a_withdrawal_and_a_contribution_by_hand(
    env: Env,
    svc: ManualMovements,  # noqa: F811
    ids: dict[str, int],  # noqa: F811
) -> None:
    matches = MatchService(env.factory, today=lambda: date(2024, 12, 31))

    def add(account: str, kind: MovementType, amount: str, **kw: Any) -> int:
        return svc.create(mv(ids, account, type=kind, amount=D(amount), **kw), ADMIN)

    out = add(
        "cash", MT.WITHDRAWAL, "-1000", trade_date=date(2024, 5, 17), value_date=date(2024, 5, 16)
    )
    inn = add("cash2", MT.CONTRIBUTION, "1000", trade_date=date(2024, 5, 16))
    other = add("cash2", MT.CONTRIBUTION, "999", trade_date=date(2024, 5, 16))
    same = add("cash", MT.CONTRIBUTION, "1000", trade_date=date(2024, 5, 16))

    def refused(a: int, b: int) -> str:
        with pytest.raises(MatchError) as exc:
            matches.pair_cash(a, b, ADMIN)
        return exc.value.code

    assert refused(out, other) == "E_PAIR_AMOUNT"
    assert refused(inn, other) == "E_PAIR_TYPES"  # two that arrive
    assert refused(out, same) == "E_PAIR_SAME_ACCOUNT"
    match_id = matches.pair_cash(inn, out, ADMIN)  # either order
    assert match_id is not None
    a, b = stored(env, out), stored(env, inn)
    assert (a.type, b.type) == (MT.TRANSFER_OUT, MT.TRANSFER_IN)
    assert (a.transfer_peer_id, b.transfer_peer_id) == (inn, out)
    assert (a.trade_date, a.value_date) == (date(2024, 5, 17), date(2024, 5, 16))  # unchanged
    matches.undo(match_id, ADMIN)
    assert (stored(env, out).type, stored(env, inn).type) == (MT.WITHDRAWAL, MT.CONTRIBUTION)
    # without a value date, by hand the entry may be up to 3 days before the exit
    early_out = add("cash", MT.WITHDRAWAL, "-7", trade_date=date(2024, 5, 19))
    early_in = add("cash2", MT.CONTRIBUTION, "7", trade_date=date(2024, 5, 16))
    assert matches.pair_cash(early_out, early_in, ADMIN) is not None
    late_in = add("cash2", MT.CONTRIBUTION, "8", trade_date=date(2024, 5, 15))
    late_out = add("cash", MT.WITHDRAWAL, "-8", trade_date=date(2024, 5, 19))
    assert refused(late_out, late_in) == "E_PAIR_DATES"
    # two transfers are left to the old pairing
    t_out = add("cash", MT.TRANSFER_OUT, "-5", trade_date=date(2024, 5, 19))
    t_in = add("cash2", MT.TRANSFER_IN, "5", trade_date=date(2024, 5, 18))
    assert matches.pair_cash(t_out, t_in, ADMIN) is None
    svc.pair(t_out, t_in, ADMIN)
    assert stored(env, t_out).transfer_peer_id == t_in
