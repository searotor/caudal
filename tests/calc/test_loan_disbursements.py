"""Phased disbursement of a loan (self-build mortgage, 0.1.0.dev10). Invented loan, figures by hand.

Loan B of SPEC 5.13.5 (10 000,00 in all, 6 monthly installments, 12 % fixed, 30/360, French,
signed 2025-01-01) with 4 000,00 disbursed on 2025-03-16: 6 000,00 are owed from the signing.
i = 0,01 per month.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal as D

import pytest

from app.core.calc.loans import (
    LoanEventRow,
    annuity,
    build_schedule,
    outstanding,
    q2,
)
from app.core.calc.model import LoanError
from tests.calc.test_loans import TODAY, event, terms

RATE = D("0.01")


def disb(on: date, amount: str, eid: int = 9) -> LoanEventRow:
    return LoanEventRow(eid, "disbursement", on, D(amount), None, None, None)


def test_interest_from_each_disbursement_and_the_same_end() -> None:
    s = build_schedule(terms(), [], [disb(date(2025, 3, 16), "4000.00")], TODAY)
    x = s.installments
    a1 = annuity(D("6000.00"), RATE, 6)  # on what was disbursed at the signing
    assert x[0].payment == a1
    assert x[1].payment == a1
    b2 = x[1].balance_after
    # installment 3 (1 Mar - 1 Apr): B2 × 1 % + 4 000 × 12 % × 15/360 = q(B2 × 0,01) + 20,00
    assert x[2].interest == q2(b2 * RATE) + D("20.00")
    assert x[2].payment == a1  # the payment changes from the next installment
    assert x[2].balance_after == b2 - (a1 - x[2].interest) + D("4000.00")
    # from installment 4 the payment is recalculated on the balance, keeping the end date
    assert x[3].payment == annuity(x[2].balance_after, RATE, 3)
    assert len(x) == 6
    assert x[-1].due == date(2025, 7, 1)
    assert x[-1].balance_after == 0
    # the debt: only what was disbursed
    assert outstanding(s, date(2025, 1, 1)) == D("6000.00")
    assert outstanding(s, date(2025, 3, 15)) == b2
    assert outstanding(s, date(2025, 3, 16)) == b2 + D("4000.00")
    assert [e.kind for e in s.events] == ["disbursement"]


def test_during_a_grace_only_interest_is_paid() -> None:
    events = [event("grace", date(2025, 1, 1), 3), disb(date(2025, 2, 16), "4000.00")]
    s = build_schedule(terms(), [], events, TODAY)
    x = s.installments
    assert x[0].interest == D("60.00")
    assert x[0].principal == 0
    # 1 Feb - 1 Mar: 6 000 × 1 % + 4 000 × 12 % × 15/360
    assert x[1].interest == D("80.00")
    assert x[1].payment == D("80.00")
    assert x[2].interest == D("100.00")  # 10 000 × 1 %
    assert x[3].payment == annuity(D("10000.00"), RATE, 3)  # after the grace, the end kept


def test_wrong_disbursements_are_refused() -> None:
    with pytest.raises(LoanError) as exc:  # more than the loan
        build_schedule(terms(), [], [disb(date(2025, 3, 16), "10000.01")], TODAY)
    assert exc.value.code == "E_LOAN_DISBURSED_TOO_MUCH"
    for on in (date(2025, 1, 1), date(2025, 6, 15), date(2026, 1, 1)):
        with pytest.raises(LoanError):  # at the signing, in the last period or after the end
            build_schedule(terms(), [], [disb(on, "100.00")], TODAY)
    with pytest.raises(LoanError):
        build_schedule(terms(), [], [disb(date(2025, 3, 16), "1.001")], TODAY)


def test_everything_disbursed_later_owes_nothing_before() -> None:
    s = build_schedule(terms(), [], [disb(date(2025, 1, 16), "10000.00")], TODAY)
    # 1 Jan - 1 Feb: nothing owed, then 10 000 × 12 % × 15/360 = 50,00 of interest
    assert s.installments[0].interest == D("50.00")
    assert s.installments[0].principal == 0
    assert s.installments[1].payment == annuity(D("10000.00"), RATE, 5)


@pytest.mark.parametrize("system", ["french", "german"])
def test_nothing_disbursed_at_the_signing_and_the_first_disbursement_later(system: str) -> None:
    # 10 000 disbursed on 16 Mar: nothing owed in installments 1 and 2, then
    # 10 000 × 12 % × 15/360 = 50,00 of interest in installment 3
    s = build_schedule(terms(system=system), [], [disb(date(2025, 3, 16), "10000.00")], TODAY)
    x = s.installments
    assert [i.payment for i in x[:2]] == [0, 0]
    assert x[2].interest == D("50.00")
    assert x[2].balance_after == D("10000.00")
    assert len(x) == 6  # the end date is kept
    assert x[-1].balance_after == 0
    if system == "french":
        assert x[3].payment == annuity(D("10000.00"), RATE, 3)
    else:
        assert x[3].principal == D("3333.33")


def test_nothing_disbursed_at_the_signing_within_an_interest_only_start() -> None:
    s = build_schedule(
        terms(),
        [],
        [event("grace", date(2025, 2, 1), 3), disb(date(2025, 3, 16), "10000.00")],
        TODAY,
    )
    x = s.installments
    assert [i.principal for i in x[:3]] == [0, 0, 0]
    assert x[2].interest == D("50.00")
    assert x[3].interest == D("100.00")
    assert x[-1].balance_after == 0
    assert len(x) == 6


def test_every_payment_on_the_last_day_of_the_month() -> None:
    from app.core.calc.loans import RateEntry, boundary_of, installment_dates

    t = terms(
        signed_on=date(2023, 1, 18),
        first_payment_on=date(2023, 1, 31),
        n_payments=16,
        month_end=True,
    )
    dates = installment_dates(t, 16)
    assert dates[:3] == [date(2023, 1, 31), date(2023, 2, 28), date(2023, 3, 31)]
    assert date(2024, 2, 29) in dates
    assert dates[-1] == date(2024, 4, 30)
    assert boundary_of(t, date(2023, 4, 30)) == 4
    assert boundary_of(t, date(2023, 4, 28)) is None
    rates = [RateEntry(date(2023, 6, 30), "rate", D("1.5"))]  # applies from installment 7
    s = build_schedule(t, rates, [event("grace", date(2023, 1, 18), 4)], TODAY)
    x = s.installments
    assert [i.principal for i in x[:4]] == [0, 0, 0, 0]
    assert x[5].rate == D("12")
    assert x[6].rate == D("1.5")
    assert x[-1].due == date(2024, 4, 30)
    assert x[-1].balance_after == 0
    without = terms(first_payment_on=date(2023, 1, 30), signed_on=date(2023, 1, 18), month_end=True)
    with pytest.raises(LoanError) as exc:
        build_schedule(without, [], [], TODAY)
    assert exc.value.code == "E_LOAN_MONTH_END"


def test_a_day_count_of_its_own_for_the_interest_only_payments() -> None:
    """0.1.0.dev12: actual/360 in the grace and 30/360 afterwards (computed by hand)."""
    grace = [event("grace", date(2025, 1, 1), 2)]
    same = build_schedule(terms(), [], grace, TODAY).installments
    own = build_schedule(terms(grace_day_count="act_360"), [], grace, TODAY).installments
    assert [i.interest for i in same[:3]] == [D("100.00")] * 3
    # 10 000 × 12 % × 31 / 360 and × 28 / 360; then a regular month of 30/360
    assert [i.interest for i in own[:3]] == [D("103.33"), D("93.33"), D("100.00")]
    assert [i.principal for i in own[:2]] == [0, 0]
    assert [(i.due, i.payment) for i in own[2:]] == [(i.due, i.payment) for i in same[2:]]
    # without a grace it changes nothing
    plain = build_schedule(terms(grace_day_count="act_360"), [], [], TODAY).installments
    assert plain == build_schedule(terms(), [], [], TODAY).installments
