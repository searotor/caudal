"""Prepayments between two installments (SPEC 5.13.4 and 16.3.12; criteria 3.x, 3.z and 3.aa).

Invented loans. The figures were worked out by hand with the rules of the SPEC, never copied from
the program. B = what is owed when the period starts, X = the principal that is reduced, I = q(B × r
× days to the prepayment), P = q((B − X) × r × period) + q(X × r × days). Loan B of 5.13.5:
10 000,00, 6 monthly installments, 12 % (1 % a month), 30/360, French, signed 2025-01-01; it owes
6 732,79 after installment 2 (1 March). 1 / a_4 = 1 / 3,9019655517.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
from typing import Any

import pytest
from hypothesis import example, given, reject
from hypothesis import strategies as st

from app.core.calc.loans import (
    AppliedEvent,
    LoanEventRow,
    LoanTerms,
    PrepaymentTooMuchError,
    RateEntry,
    Schedule,
    end_date,
    installment_date,
    outstanding,
)
from app.core.calc.model import LoanError
from tests.calc.test_loans import PROPERTY, build, event, loans, prepayment, rows, terms

MID = date(2025, 3, 16)
CHARGES = ("next_installment", "deducted", "separate")


def pre(amount: str, charge: str = "next_installment", on: date = MID, **kw: Any) -> LoanEventRow:
    row = prepayment(on, amount, kw.pop("mode", "reduce_payment"), kw.pop("fee", None))
    return replace(row, interest_charge=charge, **kw)


def disb(on: date, amount: str) -> LoanEventRow:
    return LoanEventRow(9, "disbursement", on, D(amount), None, None, None)


def prepaid(s: Schedule) -> list[AppliedEvent]:
    return [e for e in s.events if e.kind == "prepayment"]


def interest(s: Schedule) -> D:
    return sum((x.interest for x in s.installments), D(0)) + sum(
        (e.interest for e in s.events), D(0)
    )


def refused(t: LoanTerms, events: list[LoanEventRow]) -> LoanError:
    with pytest.raises(LoanError) as err:
        build(t, events=events)
    return err.value


# ---------------------------------------------------------------- 3.x: the example of 16.3.12


def test_interest_in_the_next_installment() -> None:
    """2 000,00 and a fee of 20,00 on 16 March. I = 6 732,79 × 1 % × 15/30 = 33,66. 4 732,79 are
    left: A = 4 732,79 / a_4 = 1 212,92. P = 47,33 + 2 000 × 1 % × 15/30 = 57,33. Installment 3 =
    (1 212,92 − 47,33) + 57,33 = 1 222,92; 4) 35,67; 5) 23,90; 6) 12,01 + 1 200,93."""
    s = build(terms(), events=[pre("2000.00", fee="20.00")])
    [e] = prepaid(s)
    assert (e.principal, e.interest, e.fee, e.charge) == (D("2000.00"), 0, D("20.00"), D("2020.00"))
    assert (e.accrued, e.after_seq, e.on) == (D("33.66"), 2, MID)
    assert rows(s)[2:] == [
        ("1222.92", "57.33", "1165.59", "3567.20"),
        ("1212.92", "35.67", "1177.25", "2389.95"),
        ("1212.92", "23.90", "1189.02", "1200.93"),
        ("1212.94", "12.01", "1200.93", "0.00"),
    ]
    assert outstanding(s, date(2025, 3, 15)) == D("6732.79")
    assert outstanding(s, MID) == outstanding(s, date(2025, 3, 31)) == D("4732.79")


def test_interest_deducted_from_what_is_paid() -> None:
    """X = 2 000 − 33,66 = 1 966,34; 4 766,45 are left: A = 1 221,55. P = 47,66 + 9,83 = 57,49 and
    23,83 are left for installment 3: (1 221,55 − 47,66) + 23,83 = 1 197,72."""
    s = build(terms(), events=[pre("2000.00", "deducted", fee="20.00")])
    [e] = prepaid(s)
    assert (e.principal, e.interest, e.charge) == (D("1966.34"), D("33.66"), D("2020.00"))
    assert rows(s)[2] == ("1197.72", "23.83", "1173.89", "3592.56")
    assert [x.payment for x in s.installments[3:]] == [D("1221.55")] * 2 + [D("1221.55")]
    assert outstanding(s, MID) == D("4766.45")


def test_interest_in_a_charge_of_its_own() -> None:
    """X = 2 000: the first schedule, but 33,66 of the 57,33 are paid on 16 March."""
    s = build(terms(), events=[pre("2000.00", "separate", fee="20.00")])
    [e] = prepaid(s)
    assert (e.principal, e.interest, e.charge) == (D("2000.00"), D("33.66"), D("2053.66"))
    assert rows(s)[2] == ("1189.26", "23.67", "1165.59", "3567.20")
    assert s.installments[3:] == build(terms(), events=[pre("2000.00")]).installments[3:]
    [year] = s.years
    assert year.interest == interest(s)  # with the interest of the event
    assert (year.prepaid, year.prepayment_fees) == (D("2000.00"), D("20.00"))
    assert year.payments == sum((x.payment for x in s.installments), D(0))


def test_reduce_term() -> None:
    """A = 1 725,48 is kept: a_2 × A = 3 399,87 < 4 732,79 ≤ a_3 × A = 5 074,6, so three are left,
    with number 3. 3) 1 678,15 + 57,33 = 1 735,48; 4) 30,55 and 1 694,93; 5) 13,60 and 1 359,71."""
    s = build(terms(), events=[pre("2000.00", mode="reduce_term")])
    assert prepaid(s)[0].charge == D("2000.00")
    assert rows(s)[2:] == [
        ("1735.48", "57.33", "1678.15", "3054.64"),
        ("1725.48", "30.55", "1694.93", "1359.71"),
        ("1373.31", "13.60", "1359.71", "0.00"),
    ]


@pytest.mark.parametrize("charge", CHARGES)
@pytest.mark.parametrize("mode", ["reduce_payment", "reduce_term"])
def test_cancellation(charge: str, mode: str) -> None:
    """Everything owed: B + I + F = 6 732,79 + 33,66 + 60 = 6 826,45, whatever is stored."""
    s = build(terms(), events=[pre("6732.79", charge, mode=mode, fee="60.00")])
    [e] = prepaid(s)
    assert (e.principal, e.interest, e.fee) == (D("6732.79"), D("33.66"), D("60.00"))
    assert e.charge == D("6826.45")
    assert len(s.installments) == 2
    assert s.cancelled_on == end_date(s) == MID
    assert (outstanding(s, date(2025, 3, 15)), outstanding(s, MID)) == (D("6732.79"), 0)


# ---------------------------------------------------------------- 3.x: other systems


def test_german() -> None:
    """C = 1 666,67; 6 666,66 owed after 2. I = 33,33. 4 666,66 left, P = 46,67 + 10,00 = 56,67.
    Reduce payment: C = q(1 166,665) = 1 166,66. Reduce term: ⌈4 666,66 / 1 666,67⌉ = 3."""
    german = terms(system="german")
    s = build(german, events=[pre("2000.00")])
    assert prepaid(s)[0].accrued == D("33.33")
    assert rows(s)[2:] == [
        ("1223.33", "56.67", "1166.66", "3500.00"),
        ("1201.66", "35.00", "1166.66", "2333.34"),
        ("1189.99", "23.33", "1166.66", "1166.68"),
        ("1178.35", "11.67", "1166.68", "0.00"),
    ]
    s = build(german, events=[pre("2000.00", "separate", mode="reduce_term")])
    assert prepaid(s)[0].charge == D("2033.33")
    assert rows(s)[2:] == [
        ("1690.01", "23.34", "1666.67", "2999.99"),  # 56,67 − 33,33
        ("1696.67", "30.00", "1666.67", "1333.32"),
        ("1346.65", "13.33", "1333.32", "0.00"),
    ]


def test_bullet() -> None:
    """10 000 owed: I = 50,00. X = 4 000: P = 60 + 20 = 80, 30 left. Deducted: X = 3 950,
    P = 60,50 + 19,75 = 80,25, 30,25 left and 6 050 at the end."""
    bullet = terms(system="bullet")
    s = build(bullet, events=[pre("4000.00", "separate")])
    assert prepaid(s)[0].charge == D("4050.00")
    assert [x.payment for x in s.installments[2:]] == [D(30), D(60), D(60), D(6060)]
    s = build(bullet, events=[pre("4000.00", "deducted")])
    assert prepaid(s)[0].principal == D("3950.00")
    assert [x.payment for x in s.installments[2:]] == [
        D("30.25"),
        D("60.50"),
        D("60.50"),
        D("6110.50"),
    ]


def test_actual_360() -> None:
    """Periods of 31, 28 and 31 days: I_1 = 103,33, B_1 = 8 377,85; I_2 = q(78,1933) = 78,19,
    B_2 = 6 730,56. 15 days: I = q(33,6528) = 33,65. 4 730,56 left: A = 4 730,56 / a_4 = 1 212,35;
    31 days of it, q(48,8825) = 48,88; P = 48,88 + 10,00 = 58,88."""
    t = terms(day_count="act_360")
    s = build(t, events=[pre("2000.00")])
    assert rows(s)[:2] == [
        ("1725.48", "103.33", "1622.15", "8377.85"),
        ("1725.48", "78.19", "1647.29", "6730.56"),
    ]
    assert prepaid(s)[0].accrued == D("33.65")
    assert rows(s)[2] == ("1222.35", "58.88", "1163.47", "3567.09")
    s = build(t, events=[pre("2000.00", "separate")])
    assert rows(s)[2] == ("1188.70", "25.23", "1163.47", "3567.09")
    assert prepaid(build(t, events=[pre("6730.56")]))[0].charge == D("6764.21")


def test_irregular_first_period() -> None:
    """Signed on 15 January, first payment on 1 March (46 days 30E/360); 4 000 on 1 February, 16
    days after signing: I = q(10 000 × 12 % × 16/360) = 53,33. 6 000 left: A = 6 000 / a_6 =
    1 035,29, C_1 = 1 035,29 − 60 = 975,29. P = 6 000 × 12 % × 46/360 + 4 000 × 12 % × 16/360 =
    92,00 + 21,33 = 113,33."""
    t = terms(signed_on=date(2025, 1, 15), first_payment_on=date(2025, 3, 1))
    on = date(2025, 2, 1)
    s = build(t, events=[pre("4000.00", on=on)])
    assert (prepaid(s)[0].after_seq, prepaid(s)[0].accrued) == (0, D("53.33"))
    assert rows(s)[0] == ("1088.62", "113.33", "975.29", "5024.71")
    s = build(t, events=[pre("4000.00", "separate", on=on)])
    assert rows(s)[0] == ("1035.29", "60.00", "975.29", "5024.71")
    # cancelled in the first period: not a single installment
    s = build(t, events=[pre("10000.00", on=on)])
    assert (s.installments, end_date(s)) == ((), on)
    assert prepaid(s)[0].charge == D("10053.33")
    assert (outstanding(s, date(2025, 1, 31)), outstanding(s, on)) == (D("10000.00"), 0)
    assert [(y.year, y.payments, y.interest) for y in s.years] == [(2025, 0, D("53.33"))]


def test_irregular_first_period_with_actual_days() -> None:
    """act/365, German: 45 days from 15 January to 1 March and 17 to 1 February. I = q(10 000 × 12 %
    × 17/365) = 55,89; P = q(6 000 × 12 % × 45/365) + q(4 000 × 12 % × 17/365) = 88,77 + 22,36 =
    111,13; C = 1 000,00."""
    t = terms(
        system="german", day_count="act_365",
        signed_on=date(2025, 1, 15), first_payment_on=date(2025, 3, 1),
    )  # fmt: skip
    s = build(t, events=[pre("4000.00", "separate", on=date(2025, 2, 1))])
    assert prepaid(s)[0].interest == D("55.89")
    assert rows(s)[0] == ("1055.24", "55.24", "1000.00", "5000.00")


# ---------------------------------------------------------------- several, grace, limits


def test_several_in_a_period() -> None:
    """16 March: 2 000 deferred. 21 March (20 days): 1 000 with its interest apart. I_2 = 4 732,79 ×
    1 % × 20/30 + 2 000 × 1 % × 15/30 = 31,55 + 10,00 = 41,55, nothing was charged before. 3 732,79
    left: P = 37,33 + 10,00 + 6,67 = 54,00, so 12,45 in installment 3; A = 3 732,79 / a_4 =
    q(956,644) = 956,64."""
    second = pre("1000.00", "separate", on=date(2025, 3, 21), id=2)
    s = build(terms(), events=[second, pre("2000.00")])
    assert [(e.event_id, e.principal, e.interest) for e in prepaid(s)] == [
        (1, D("2000.00"), 0),
        (2, D("1000.00"), D("41.55")),
    ]
    assert rows(s)[2] == ("931.76", "12.45", "919.31", "2813.48")
    # with the first one charged at once, the second only pays what is left: 41,55 − 33,66
    s = build(terms(), events=[second, pre("2000.00", "separate")])
    assert [e.interest for e in prepaid(s)] == [D("33.66"), D("7.89")]
    assert rows(s)[2] == ("931.76", "12.45", "919.31", "2813.48")
    # and a cancellation pays everything that was left for the next installment
    s = build(terms(), events=[pre("2000.00"), pre("4732.79", on=date(2025, 3, 21), id=2)])
    assert prepaid(s)[1].charge == D("4732.79") + D("41.55")
    assert refused(terms(), [pre("1.00"), pre("2.00", id=2)]).code == "E_LOAN_EVENT_CONFLICT"


def test_after_what_happens_on_the_installment() -> None:
    """On 1 March 2 732,79 are prepaid (4 000 left) and the rate goes to 6 %. On 16 March the
    interest is at the new rate and on the new debt: 4 000 × 0,5 % × 15/30 = 10,00."""
    boundary = prepayment(date(2025, 3, 1), "2732.79", "reduce_payment")
    s = build(
        terms(),
        rates=[RateEntry(date(2025, 3, 1), "rate", D(6))],
        events=[pre("1000.00", "separate", id=2), boundary],
    )
    assert [(e.event_id, e.interest, e.balance_after) for e in prepaid(s)] == [
        (1, 0, D("4000.00")),
        (2, D("10.00"), D("3000.00")),
    ]
    assert s.installments[2].interest == D("7.50")  # 15,00 + 2,50 − 10,00


def test_inside_a_grace() -> None:
    """Interest only in 1-3, actual/360 while it lasts. 16 February: I = q(10 000 × 12 % × 15/360) =
    50,00. Reduce payment: 8 000 left, 28 days 74,67 + 2 000 × 12 % × 15/360 = 10,00; the payment
    is worked out when the grace ends, 8 000 / a_3 (2,9409852071) = 2 720,18."""
    t = terms(grace_day_count="act_360")
    grace = event("grace", date(2025, 1, 1), 3)
    on = date(2025, 2, 16)
    s = build(t, events=[grace, pre("2000.00", on=on)])
    assert rows(s)[1] == ("84.67", "84.67", "0.00", "8000.00")
    assert rows(s)[2] == ("82.67", "82.67", "0.00", "8000.00")
    assert s.installments[3].payment == D("2720.18")
    assert s.installments[-1].balance_after == 0
    s = build(t, events=[grace, pre("10000.00", on=on, mode="reduce_term")])
    assert prepaid(s)[0].charge == D("10050.00")
    # also on the date of an installment, and never to reduce the term
    boundary = date(2025, 3, 1)
    s = build(t, events=[grace, pre("2000.00", on=boundary)])
    assert s.installments[3].payment == D("2720.18")
    assert build(t, events=[grace, pre("10000.00", on=boundary)]).cancelled_on == boundary
    for day in (on, boundary):
        error = refused(t, [grace, pre("2000.00", on=day, mode="reduce_term")])
        assert (error.code, error.detail["reason"]) == ("E_LOAN_EVENT_CONFLICT", "grace")


def test_with_a_disbursement_in_the_period() -> None:
    """6 000 at the signing, 4 000 on 11 March. At most what was owed on 1 March can be prepaid."""
    late = disb(date(2025, 3, 11), "4000.00")
    owed = build(terms(), events=[late]).installments[1].balance_after
    total = str(owed + D("4000.00"))
    error = refused(terms(), [late, pre(total)])
    assert error.code == "E_LOAN_PREPAYMENT_TOO_MUCH"
    assert isinstance(error, PrepaymentTooMuchError)
    assert error.maximum == owed
    assert not any(isinstance(v, D) for v in error.detail.values())  # it reaches the logs
    s = build(terms(), events=[late, pre(str(owed))])
    assert s.cancelled_on is None
    assert outstanding(s, MID) == D("4000.00")
    assert s.installments[-1].balance_after == 0
    # 4 000 × 12 % × 20/360 from the disbursement stay in installment 3, and the steps are in order
    s = build(terms(), events=[late, pre("1000.00", "separate")])
    days = [on for on, _ in s.balance_steps]
    assert days == sorted(days)
    without = build(terms(), events=[late])
    assert interest(s) < interest(without)
    assert [outstanding(s, date(2025, 3, d)) for d in (10, 11, 16)] == [
        owed, owed + 4000, owed + 3000,
    ]  # fmt: skip
    # a disbursement after a cancellation, or in what becomes the last period
    after = disb(date(2025, 3, 20), "4000.00")
    assert refused(terms(), [after, pre(str(owed))]).code == "E_LOAN_EVENT_CONFLICT"
    almost = pre(str(owed - 1), mode="reduce_term")
    for other in (late, after):
        assert refused(terms(), [other, almost]).code == "E_LOAN_EVENT_CONFLICT"


def test_limits_and_dates() -> None:
    assert refused(terms(), [pre("33.66", "deducted")]).code == "E_LOAN_PREPAYMENT_TOO_LITTLE"
    assert prepaid(build(terms(), events=[pre("33.67", "deducted")]))[0].principal == D("0.01")
    assert refused(terms(), [pre("6732.80")]).code == "E_LOAN_PREPAYMENT_TOO_MUCH"
    # deducted: B + I leaves nothing; one cent more is too much, and that is the maximum said
    whole = build(terms(), events=[pre("6766.45", "deducted")])
    assert (whole.cancelled_on, prepaid(whole)[0].charge) == (MID, D("6766.45"))
    error = refused(terms(), [pre("6766.46", "deducted")])
    assert isinstance(error, PrepaymentTooMuchError)
    assert error.maximum == D("6766.45")
    for on, code in (
        (date(2024, 12, 31), "E_LOAN_EVENT_DATE"),
        (date(2025, 7, 2), "E_LOAN_EVENT_CONFLICT"),
        (date(2090, 7, 2), "E_LOAN_EVENT_CONFLICT"),
    ):
        assert refused(terms(), [pre("1.00", on=on)]).code == code
    assert refused(terms(), [replace(event("grace", MID, 1), on=MID)]).code == "E_LOAN_EVENT_DATE"
    # the last period: installment 6 is what is left
    s = build(terms(), events=[pre("500.00", on=date(2025, 6, 30))])
    assert (len(s.installments), s.installments[-1].balance_after) == (6, 0)


def test_february_counts_up_to_32_days() -> None:
    """Paid on the last day of the month: 28 February to 30 March are 32 days 30E/360 in a period of
    30. 8 374,52 owed. Reducing 2 000: P = 63,75 + q(21,3333) = 85,08, so I (89,33) stays at 85,08
    and installment 2 has no interest. Cancelling: a whole month, 83,75."""
    t = terms(signed_on=date(2025, 1, 31), first_payment_on=date(2025, 2, 28), month_end=True)
    on = date(2025, 3, 30)
    s = build(t, events=[pre("2000.00", "separate", on=on)])
    assert prepaid(s)[0].interest == D("85.08")
    assert s.installments[1].interest == 0
    s = build(t, events=[pre("2000.00", "deducted", on=on)])
    # 2 000 − 89,33 = 1 910,67 would leave P = q(64,6385) + q(20,3805) = 85,02: that is I, and with
    # X = 1 914,98, P = q(64,5954) + q(20,4265) = 85,03
    assert (prepaid(s)[0].interest, prepaid(s)[0].principal) == (D("85.02"), D("1914.98"))
    assert s.installments[1].interest == D("0.01")
    assert prepaid(build(t, events=[pre("8374.52", on=on)]))[0].interest == D("83.75")


# ---------------------------------------------------------------- 3.z and 3.aa: properties


Case = tuple[LoanTerms, list[RateEntry], list[LoanEventRow]]


def never_negative(case: Case) -> bool:
    """Whether the loan charges interest all its life. Asked of the loan as it was: after a full
    repayment there may be no installment left to look at."""
    return case[0].initial_rate >= 0 and all(x.rate >= 0 for x in build(*case).installments)


@st.composite
def between(draw: st.DrawFn) -> tuple[Case, LoanEventRow, D]:
    """A random loan (tests of the schedule) and a prepayment between two of its installments."""
    t, rates, events = draw(loans())
    k = draw(st.integers(1, t.n_payments))
    start, due = installment_date(t, k - 1), installment_date(t, k)
    gap = (due - start).days
    if gap < 2:
        reject()
    on = start + timedelta(days=draw(st.integers(1, gap - 1)))
    try:
        owed = outstanding(build(t, rates, events), on)
    except LoanError:
        reject()
    cents = int(owed * 100)
    if cents < 1:
        reject()
    amount = D(draw(st.integers(1, cents))) / 100
    mode = "reduce_payment" if t.system == "bullet" else draw(
        st.sampled_from(["reduce_payment", "reduce_term"])
    )  # fmt: skip
    return (t, rates, events), replace(prepayment(on, str(amount), mode), id=500), owed


# A loan at -0.71 % repaid whole the day after it is signed: no installment is left.
NEGATIVE_CANCELLED = (
    (
        terms(
            principal=D("253.53"), signed_on=date(2020, 1, 1), first_payment_on=date(2020, 2, 1),
            n_payments=6, initial_rate=D("-0.71"),
        ),
        [],
        [],
    ),
    replace(prepayment(date(2020, 1, 2), "253.53", "reduce_payment"), id=500),
    D("253.53"),
)  # fmt: skip


@PROPERTY
@given(case=between())
@example(case=NEGATIVE_CANCELLED)
def test_the_three_options_agree(case: tuple[Case, LoanEventRow, D]) -> None:
    (t, rates, events), row, owed = case

    def run(charge: str, amount: D | None) -> Schedule:
        entry = replace(row, interest_charge=charge, amount=amount)  # type: ignore[arg-type]
        return build(t, rates, [*events, entry])

    try:
        later = run("next_installment", row.amount)
        apart = run("separate", row.amount)
    except LoanError as err:  # what comes after does not fit any more (a shorter term)
        if err.code in (
            "E_LOAN_EVENT_CONFLICT",
            "E_LOAN_RATE_DATE",
            "E_LOAN_NEGATIVE_AMORTIZATION",
        ):
            reject()
        raise
    schedules = [later, apart]
    [mine] = [e for e in apart.events if e.event_id == 500]
    paid = mine.principal + mine.interest
    if row.amount != owed and 0 < paid != owed:
        # the same principal, with what was charged at once taken out of what is paid
        less = run("deducted", paid)
        [other] = [e for e in less.events if e.event_id == 500]
        assert other.principal + other.interest == paid
        if other.principal == mine.principal:
            schedules.append(less)
    for s in schedules:
        assert interest(s) == interest(later)
        assert s.balance_steps == later.balance_steps
        assert s.balance_steps[-1][1] == 0
        assert [x.principal for x in s.installments] == [x.principal for x in later.installments]
        if never_negative((t, rates, events)):
            assert all(x.interest >= 0 for x in s.installments)
            assert all(e.interest >= 0 for e in s.events)
        assert all(x.payment == x.principal + x.interest for x in s.installments)
        assert sum((y.interest for y in s.years), D(0)) == interest(s)


@PROPERTY
@given(
    case=loans(), k=st.integers(1, 60), share=st.integers(1, 99), days=st.lists(
        st.integers(1, 27), min_size=2, max_size=4, unique=True
    ), charges=st.lists(st.sampled_from(CHARGES), min_size=4, max_size=4),
)  # fmt: skip
def test_several_in_a_period_end_at_zero(
    case: Case, k: int, share: int, days: list[int], charges: list[str]
) -> None:
    t, rates, events = case
    start = installment_date(t, k)
    if k >= t.n_payments or max(days) >= (installment_date(t, k + 1) - start).days:
        reject()
    extra = [
        replace(
            prepayment(start + timedelta(days=d), str(t.principal * share // 1000 + 1),
                       "reduce_payment"),
            id=500 + n, interest_charge=charges[n],
        )
        for n, d in enumerate(days)
    ]  # fmt: skip
    try:
        s = build(t, rates, [*events, *extra])
    except LoanError:
        reject()
    assert s.balance_steps[-1][1] == 0
    reduced = sum((e.principal for e in s.events), D(0))
    assert sum((x.principal for x in s.installments), D(0)) + reduced == t.principal
    if never_negative((t, rates, events)):
        assert all(x.interest >= 0 for x in s.installments)
        assert all(e.interest >= 0 for e in s.events)


@pytest.mark.parametrize("system", ["french", "german", "bullet"])
@pytest.mark.parametrize("day_count", ["30_360", "act_365", "act_360"])
def test_the_day_after_an_installment(system: str, day_count: str) -> None:
    """2 000,00 on 2 March instead of on 1 March: one more day of interest on them, q(2 000 × 12 % /
    360) = 0,67 (0,66 with 365), in installment 3, and nothing else."""
    t = terms(system=system, day_count=day_count)
    on = build(t, events=[pre("2000.00", on=date(2025, 3, 1))])
    after = build(t, events=[pre("2000.00", on=date(2025, 3, 2))])
    day = D("0.66") if day_count == "act_365" else D("0.67")
    third, other = on.installments[2], after.installments[2]
    assert other == replace(third, payment=third.payment + day, interest=third.interest + day)
    assert after.installments[:2] == on.installments[:2]
    assert after.installments[3:] == on.installments[3:]
