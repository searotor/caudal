"""Amortization schedules (SPEC 5.13.2-5.13.5; row 8c of 13, criteria 3, 4 and 5).

Every figure below was computed by hand in SPEC 5.13.5 (invented loans) and is repeated in the
comments; the tests check them to the cent. Notation: i = rate per period, a_m = Σ_{k=1..m}
(1 + i)^(−k), A = q(B / a_m), I_k = q(B_{k−1} × r × f_k).
"""

from __future__ import annotations

import random
import time
from collections.abc import Sequence
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
from typing import Any, Literal

import pytest
from hypothesis import HealthCheck, given, reject, settings
from hypothesis import strategies as st

from app.core.calc.cashflow import add_months
from app.core.calc.loans import (
    LoanEventRow,
    LoanTerms,
    RateEntry,
    Schedule,
    annuity,
    boundary_of,
    build_schedule,
    days_30e_360,
    installment_date,
    installment_dates,
    next_review,
    outstanding,
    period_fraction,
    q2,
    review_boundaries,
    step_months,
)
from app.core.calc.model import LoanError

TODAY = date(2030, 1, 1)
PROPERTY = settings(
    max_examples=1000,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.filter_too_much],
)


def terms(**kw: Any) -> LoanTerms:
    """The short reference loan B of 5.13.5: 10 000,00, 6 monthly installments, 12 % fixed,
    30/360, French, signed 2025-01-01, first payment 2025-02-01."""
    base: dict[str, Any] = {
        "id": 1,
        "currency": "EUR",
        "principal": D("10000.00"),
        "signed_on": date(2025, 1, 1),
        "first_payment_on": date(2025, 2, 1),
        "n_payments": 6,
        "frequency": "monthly",
        "system": "french",
        "day_count": "30_360",
        "rate_type": "fixed",
        "initial_rate": D("12.0000"),
        "spread": None,
        "fixed_months": None,
        "review_months": None,
        "floor": None,
        "cap": None,
        "arm_initial_cap": None,
        "arm_periodic_cap": None,
        "arm_lifetime_cap": None,
    }
    base.update(kw)
    return LoanTerms(**base)


def loan_a(system: str) -> LoanTerms:
    """Loan A: 100 000,00, 240 monthly installments, 3 % fixed, 30/360 (i = 0,0025)."""
    return terms(principal=D("100000.00"), n_payments=240, initial_rate=D("3.0000"), system=system)


def build(
    t: LoanTerms,
    rates: Sequence[RateEntry] = (),
    events: Sequence[LoanEventRow] = (),
    today: date = TODAY,
) -> Schedule:
    return build_schedule(t, list(rates), list(events), today)


def rows(s: Schedule) -> list[tuple[str, str, str, str]]:
    """(payment, interest, principal, balance) of each installment, as text."""
    return [
        (str(x.payment), str(x.interest), str(x.principal), str(x.balance_after))
        for x in s.installments
    ]


def prepayment(on: date, amount: str, mode: str, fee: str | None = None, eid: int = 1) -> Any:
    fee_value = None if fee is None else D(fee)
    return LoanEventRow(eid, "prepayment", on, D(amount), fee_value, mode, None)  # type: ignore[arg-type]


def event(kind: str, on: date, periods: int, eid: int = 2) -> LoanEventRow:
    return LoanEventRow(eid, kind, on, None, None, None, periods)  # type: ignore[arg-type]


# ---------------------------------------------------------------- 5.13.2: interest of a period


def test_interest_of_the_three_day_counts() -> None:
    """B = 10 000,00, r = 12 %, 2025-01-01 → 2025-02-01 (31 days): 30/360 100,00; act/365
    q(10 000 × 0,12 × 31 / 365) = q(101,917…) = 101,92; act/360 q(103,333…) = 103,33."""
    start, end = date(2025, 1, 1), date(2025, 2, 1)
    expected = {"30_360": "100.00", "act_365": "101.92", "act_360": "103.33"}
    for day_count, value in expected.items():
        f = period_fraction(day_count, start, end, 1, regular=True)  # type: ignore[arg-type]
        assert q2(D("10000.00") * D("0.12") * f) == D(value)
        one = build(terms(n_payments=1, day_count=day_count))
        assert one.installments[0].interest == D(value)
        assert one.installments[0].principal == D("10000.00")


def test_days_30e_360() -> None:
    assert days_30e_360(date(2025, 1, 15), date(2025, 3, 1)) == 46  # 60 − 14
    assert days_30e_360(date(2025, 1, 31), date(2025, 2, 28)) == 28
    assert days_30e_360(date(2024, 12, 31), date(2025, 1, 31)) == 30


def test_dates_follow_first_payment_and_clamp_to_month_end() -> None:
    t = terms(signed_on=date(2025, 1, 15), first_payment_on=date(2025, 1, 31), n_payments=4)
    assert installment_dates(t, 4) == [
        date(2025, 1, 31),
        date(2025, 2, 28),
        date(2025, 3, 31),
        date(2025, 4, 30),
    ]
    assert boundary_of(t, date(2025, 3, 31)) == 3
    assert boundary_of(t, date(2025, 3, 30)) is None
    assert boundary_of(t, date(2025, 1, 15)) == 0
    q = terms(frequency="quarterly", n_payments=4, first_payment_on=date(2025, 4, 1))
    assert installment_dates(q, 3) == [date(2025, 4, 1), date(2025, 7, 1), date(2025, 10, 1)]
    assert boundary_of(q, date(2025, 5, 1)) is None


# ---------------------------------------------------------------- 5.13.5 A: three systems


def test_example_a_french() -> None:
    """(1,0025)^(−240) ≈ 0,54922 → A = 250 / 0,45078 ≈ 554,598 → 554,60; I1 250,00, C1 304,60,
    B1 99 695,40; I2 = q(249,2385) = 249,24, C2 305,36, B2 99 390,04; I3 = q(248,4751) = 248,48,
    C3 306,12, B3 99 083,92. The last installment absorbs the rounding: B240 = 0."""
    s = build(loan_a("french"))
    assert annuity(D("100000.00"), D("0.0025"), 240) == D("554.60")
    assert rows(s)[:3] == [
        ("554.60", "250.00", "304.60", "99695.40"),
        ("554.60", "249.24", "305.36", "99390.04"),
        ("554.60", "248.48", "306.12", "99083.92"),
    ]
    assert len(s.installments) == 240
    assert s.installments[-1].balance_after == 0
    assert all(x.payment == D("554.60") for x in s.installments[:-1])


def test_example_a_german() -> None:
    """C = q(100 000 / 240) = 416,67; cuota 1 = 416,67 + 250,00 = 666,67, B1 99 583,33; the last
    principal is 100 000 − 239 × 416,67 = 415,87, plus its interest q(415,87 × 0,0025) = 1,04."""
    s = build(loan_a("german"))
    assert rows(s)[0] == ("666.67", "250.00", "416.67", "99583.33")
    last = s.installments[-1]
    assert (last.principal, last.interest, last.payment) == (
        D("415.87"),
        D("1.04"),
        D("416.91"),
    )
    assert all(x.principal == D("416.67") for x in s.installments[:-1])


def test_example_a_bullet() -> None:
    """Interest only, 250,00; the last installment is 100 000,00 + 250,00 = 100 250,00."""
    s = build(loan_a("bullet"))
    assert rows(s)[0] == ("250.00", "250.00", "0.00", "100000.00")
    assert s.installments[-1].payment == D("100250.00")
    assert all(x.principal == 0 for x in s.installments[:-1])


def test_us_fixed_is_the_french_system() -> None:
    assert rows(build(loan_a("us_fixed"))) == rows(build(loan_a("french")))


# ---------------------------------------------------------------- 5.13.5 B: reference loan


def test_example_b_reference_loan() -> None:
    """a6 = 5,7954764745…, A = 10 000 / a6 = 1 725,4837… → 1 725,48; 1) I 100,00, C 1 625,48,
    B 8 374,52; 2) I q(83,7452) = 83,75, C 1 641,73, B 6 732,79."""
    s = build(terms())
    assert rows(s)[:2] == [
        ("1725.48", "100.00", "1625.48", "8374.52"),
        ("1725.48", "83.75", "1641.73", "6732.79"),
    ]
    assert s.installments[-1].balance_after == 0
    assert [y.year for y in s.years] == [2025]
    assert s.years[0].principal == D("10000.00")
    assert s.years[0].payments == sum((x.payment for x in s.installments), D(0))


def test_example_b_irregular_first_period() -> None:
    """Signed 2025-01-15, first payment 2025-03-01: days 30E/360 = 60 − 14 = 46;
    X1 = q(10 000 × 0,12 × 46 / 360) − 100,00 = 153,33 − 100,00 = 53,33; installment 1 =
    1 778,81 with interest 153,33 and principal 1 625,48; the rest does not change."""
    regular = build(terms())
    s = build(terms(signed_on=date(2025, 1, 15), first_payment_on=date(2025, 3, 1)))
    first = s.installments[0]
    assert (first.payment, first.interest, first.principal) == (
        D("1778.81"),
        D("153.33"),
        D("1625.48"),
    )
    assert rows(s)[1:] == rows(regular)[1:]


def test_irregular_first_period_with_actual_days() -> None:
    """act/365, signed 2025-01-15, first 2025-03-01: f1 of [2025-02-01, 2025-03-01] = 28 / 365,
    I1 = q(10 000 × 0,12 × 28 / 365) = q(92,054…) = 92,05; X1 = q(1 200 × 45 / 365) − 92,05 =
    q(147,945…) − 92,05 = 147,95 − 92,05 = 55,90; interest 147,95, principal A − 92,05."""
    s = build(
        terms(signed_on=date(2025, 1, 15), first_payment_on=date(2025, 3, 1), day_count="act_365")
    )
    first = s.installments[0]
    assert first.interest == D("147.95")
    assert first.principal == D("1725.48") - D("92.05")
    assert first.payment == D("1725.48") + D("55.90")


# ---------------------------------------------------------------- 5.13.5 C: prepayments

D2 = date(2025, 3, 1)  # boundary 2 of loan B


def test_example_c_reduce_payment() -> None:
    """X = 2 732,79 at boundary 2 (B2 = 4 000,00), fee 27,33. a4 = 3,9019655517…, A =
    q(1 025,124…) = 1 025,12; 3) I 40,00, C 985,12, B 3 014,88; 4) I q(30,1488) = 30,15,
    C 994,97, B 2 019,91; 5) I 20,20, C 1 004,92, B 1 014,99; 6) I q(10,1499) = 10,15,
    C 1 014,99, payment 1 025,14 (the last absorbs the rounding)."""
    s = build(terms(), events=[prepayment(D2, "2732.79", "reduce_payment", "27.33")])
    assert rows(s)[2:] == [
        ("1025.12", "40.00", "985.12", "3014.88"),
        ("1025.12", "30.15", "994.97", "2019.91"),
        ("1025.12", "20.20", "1004.92", "1014.99"),
        ("1025.14", "10.15", "1014.99", "0.00"),
    ]
    [e] = s.events
    assert (e.after_seq, e.principal, e.fee, e.balance_after) == (
        2,
        D("2732.79"),
        D("27.33"),
        D("4000.00"),
    )
    assert s.years[0].prepaid == D("2732.79")
    assert s.years[0].prepayment_fees == D("27.33")
    assert s.years[0].principal + s.years[0].prepaid == D("10000.00")
    # D(d): B2 from d2 already without the prepayment
    assert outstanding(s, D2) == D("4000.00")
    assert outstanding(s, date(2025, 2, 28)) == D("8374.52")


def test_example_c_reduce_term() -> None:
    """A = 1 725,48 is kept; 1 725,48 × a2 = 3 399,87… < 4 000 ≤ 1 725,48 × a3 = 5 074,6… →
    m* = 3, N = 5. 3) I 40,00, C 1 685,48, B 2 314,52; 4) I q(23,1452) = 23,15, C 1 702,33,
    B 612,19; 5) I q(6,1219) = 6,12, C 612,19, payment 618,31."""
    s = build(terms(), events=[prepayment(D2, "2732.79", "reduce_term", "27.33")])
    assert rows(s)[2:] == [
        ("1725.48", "40.00", "1685.48", "2314.52"),
        ("1725.48", "23.15", "1702.33", "612.19"),
        ("618.31", "6.12", "612.19", "0.00"),
    ]
    assert outstanding(s, date(2025, 6, 1)) == 0
    assert outstanding(s, date(2025, 5, 31)) == D("612.19")


def test_cancellation() -> None:
    """A prepayment of the whole balance at boundary 2 ends the loan there (N = 2)."""
    s = build(terms(), events=[prepayment(D2, "6732.79", "reduce_payment")])
    assert len(s.installments) == 2
    assert s.cancelled_on == D2
    assert outstanding(s, D2) == 0
    later = prepayment(date(2025, 4, 1), "1.00", "reduce_payment", eid=5)
    with pytest.raises(LoanError) as err:
        build(terms(), events=[prepayment(D2, "6732.79", "reduce_payment"), later])
    assert err.value.code == "E_LOAN_EVENT_CONFLICT"


def test_reduce_term_not_possible_after_a_rate_rise() -> None:
    """At boundary 2 the rate rises to 40 % (i = 0,0333…): 1 725,48 × a4 ≈ 6 359 < 6 732,78, so
    no m ≤ 4 covers the balance: N stays 6, the payment is recalculated, with a warning."""
    s = build(
        terms(),
        rates=[RateEntry(D2, "rate", D("40"))],
        events=[prepayment(D2, "0.01", "reduce_term")],
    )
    assert len(s.installments) == 6
    assert "W_LOAN_TERM_NOT_REDUCED" in s.warnings
    i = D("40") / 100 / 12
    assert s.installments[2].payment == annuity(D("6732.78"), i, 4)


def test_reduce_term_in_the_german_system() -> None:
    """German loan B: C = q(10 000 / 6) = 1 666,67, B2 = 6 666,66; a prepayment of 3 000,00 leaves
    3 666,66 and m* = ⌈3 666,66 / 1 666,67⌉ = 3 → N = 5, last principal 3 666,66 − 2 × 1 666,67
    = 333,32."""
    s = build(terms(system="german"), events=[prepayment(D2, "3000.00", "reduce_term")])
    assert [x.principal for x in s.installments] == [
        D("1666.67"),
        D("1666.67"),
        D("1666.67"),
        D("1666.67"),
        D("333.32"),
    ]


# ---------------------------------------------------------------- 5.13.5 D: novation, grace


def test_example_d_novation() -> None:
    """Novation at boundary 2 to p = 6 remaining installments (N = 8): A = q(6 732,79 / a6) =
    q(1 161,7336…) = 1 161,73; installment 3: I q(67,3279) = 67,33, C 1 094,40."""
    s = build(terms(), events=[event("novation", D2, 6)])
    assert len(s.installments) == 8
    assert rows(s)[2][:3] == ("1161.73", "67.33", "1094.40")
    assert s.installments[-1].balance_after == 0


def test_example_d_grace_from_signing() -> None:
    """Grace g = 2 from the signing (date d0): installments 1 and 2 of 100,00 (interest only); at
    boundary 2, A = q(10 000 / a4) = q(2 562,8109…) = 2 562,81; installment 3: I 100,00,
    C 2 462,81, B 7 537,19. N does not change."""
    s = build(terms(), events=[event("grace", date(2025, 1, 1), 2)])
    assert rows(s)[:3] == [
        ("100.00", "100.00", "0.00", "10000.00"),
        ("100.00", "100.00", "0.00", "10000.00"),
        ("2562.81", "100.00", "2462.81", "7537.19"),
    ]
    assert [x.grace for x in s.installments] == [True, True, False, False, False, False]
    assert len(s.installments) == 6


def test_the_payment_is_worked_out_again_after_a_later_grace() -> None:
    """Loan B, grace g = 2 from 1 February (boundary 1), with B1 = 10 000 − 1 625,48 = 8 374,52.
    Installments 2 and 3 are of interest only: q(83,7452) = 83,75. At boundary 3 there are
    m = 3 left: A = q(8 374,52 × 0,01 / (1 − 1,01^−3)) = q(2 847,5219…) = 2 847,52, and not the
    1 725,48 of before, which left 5 125,39 for the last one. In the German system,
    C = q(10 000 / 6) = 1 666,67 before the grace and q(8 333,33 / 3) = 2 777,78 after it."""
    grace = event("grace", date(2025, 2, 1), 2)
    s = build(terms(), events=[grace])
    paid = [str(x.payment) for x in s.installments]
    assert paid[:5] == ["1725.48", "83.75", "83.75", "2847.52", "2847.52"]
    assert abs(s.installments[-1].payment - D("2847.52")) <= D("0.02")
    assert s.installments[-1].balance_after == 0
    german = build(terms(system="german"), events=[grace])
    capital = [str(x.principal) for x in german.installments]
    assert capital == ["1666.67", "0.00", "0.00", "2777.78", "2777.78", "2777.77"]


def test_event_conflicts_and_systems() -> None:
    grace = event("grace", date(2025, 1, 1), 3)
    inside = prepayment(D2, "100.00", "reduce_payment")
    cases: list[tuple[LoanTerms, list[LoanEventRow], str]] = [
        # inside a grace, a prepayment that reduces the term (16.3.12)
        (terms(), [grace, replace(inside, mode="reduce_term")], "E_LOAN_EVENT_CONFLICT"),
        (terms(), [grace, event("novation", D2, 6, eid=3)], "E_LOAN_EVENT_CONFLICT"),
        (terms(), [event("novation", date(2025, 3, 2), 6)], "E_LOAN_EVENT_DATE"),
        (terms(), [prepayment(date(2025, 1, 1), "1.00", "reduce_term")], "E_LOAN_EVENT_DATE"),
        (terms(), [prepayment(date(2025, 9, 1), "1.00", "reduce_term")], "E_LOAN_EVENT_CONFLICT"),
        (terms(), [prepayment(D2, "9999.00", "reduce_term")], "E_LOAN_EVENT_CONFLICT"),
        (terms(), [prepayment(D2, "1.001", "reduce_term")], "E_LOAN_AMOUNT_SCALE"),
        (terms(), [event("grace", D2, 4)], "E_LOAN_EVENT_CONFLICT"),  # g > N − j − 1
        (terms(system="bullet"), [prepayment(D2, "1.00", "reduce_term")], "E_LOAN_EVENT_SYSTEM"),
        (terms(system="bullet"), [event("grace", D2, 1)], "E_LOAN_EVENT_SYSTEM"),
        (terms(), [inside, replace(inside, id=9)], "E_LOAN_EVENT_CONFLICT"),  # same kind twice
        (terms(), [event("novation", D2, 599)], "E_LOAN_TERM"),
    ]
    for t, evs, code in cases:
        with pytest.raises(LoanError) as err:
            build(t, events=evs)
        assert err.value.code == code, (evs, code)
    # valid since 1.1.0: between two installments, and reducing the payment inside a grace
    build(terms(), events=[prepayment(date(2025, 3, 2), "1.00", "reduce_term")])
    build(terms(), events=[grace, inside])


def test_bullet_prepayment_reduces_interest() -> None:
    """Bullet loan B: after 4 000,00 prepaid at boundary 2 the interest is q(6 000 × 0,01) = 60,00
    and the last installment 6 060,00."""
    s = build(terms(system="bullet"), events=[prepayment(D2, "4000.00", "reduce_payment")])
    assert [x.interest for x in s.installments[2:]] == [D("60.00")] * 4
    assert s.installments[-1].payment == D("6060.00")


# ---------------------------------------------------------------- 5.13.5 E: ARM with caps


def arm(**kw: Any) -> LoanTerms:
    """Loan E: loan B as `us_arm`, fixed_months = 2, review_months = 2, margin 2,00, caps 1,20
    (first), 1,20 (periodic) and 1,80 (lifetime), floor 9,00."""
    return terms(
        system="us_arm",
        rate_type="mixed",
        fixed_months=2,
        review_months=2,
        spread=D("2"),
        arm_initial_cap=D("1.20"),
        arm_periodic_cap=D("1.20"),
        arm_lifetime_cap=D("1.80"),
        floor=D("9.00"),
        **kw,
    )


D4 = date(2025, 5, 1)  # boundary 4


def test_example_e_arm() -> None:
    """Boundary 2: index 11,50 → target 13,50, caps [10,80; 13,20], lifetime ≤ 13,80 → 13,20 %
    (i = 0,011): 6 732,79 × 0,011 × 1,011⁴ / (1,011⁴ − 1) = 1 729,7386… → 1 729,74. Boundary 4:
    index 12,40 → 14,40, caps [12,00; 14,40], lifetime 13,80 → 13,80 % (i = 0,0115):
    3 403,22 × 1,02313225 / 2,0115 = 1 731,0187… → 1 731,02. Installments 3) 74,06 / 1 655,68 /
    5 077,11; 4) 55,85 / 1 673,89 / 3 403,22; 5) 39,14 / 1 691,88 / 1 711,34; 6) 19,68 /
    1 711,34, payment 1 731,02. Interest 372,48, payments 10 372,48."""
    s = build(arm(), rates=[RateEntry(D2, "index", D("11.50")), RateEntry(D4, "index", D("12.40"))])
    assert rows(s)[2:] == [
        ("1729.74", "74.06", "1655.68", "5077.11"),
        ("1729.74", "55.85", "1673.89", "3403.22"),
        ("1731.02", "39.14", "1691.88", "1711.34"),
        ("1731.02", "19.68", "1711.34", "0.00"),
    ]
    assert [x.rate for x in s.installments] == [D(12)] * 2 + [D("13.20")] * 2 + [D("13.80")] * 2
    assert sum((x.interest for x in s.installments), D(0)) == D("372.48")
    assert sum((x.payment for x in s.installments), D(0)) == D("10372.48")
    assert [(r.after_seq, r.status, r.rate) for r in s.reviews] == [
        (2, "entered", D("13.20")),
        (4, "entered", D("13.80")),
    ]


def test_example_e_variants() -> None:
    """Index 5,00 at boundary 4: target 7,00 → periodic cap 13,20 − 1,20 = 12,00 (the floor 9,00
    does not act). Without a row at boundary 4 and today after d4: 13,20 is kept with
    W_LOAN_REVIEW_MISSING; with today before d4 the review is future (no warning)."""
    first = RateEntry(D2, "index", D("11.50"))
    low = build(arm(), rates=[first, RateEntry(D4, "index", D("5.00"))])
    assert low.installments[4].rate == D("12.00")
    missing = build(arm(), rates=[first], today=date(2025, 6, 1))
    assert missing.installments[4].rate == D("13.20")
    assert missing.installments[4].rate_source == "held"
    assert "W_LOAN_REVIEW_MISSING" in missing.warnings
    assert missing.reviews[1].status == "missing"
    future = build(arm(), rates=[first], today=date(2025, 4, 15))
    assert future.warnings == ()
    assert future.reviews[1].status == "future"
    assert next_review(future, date(2025, 4, 15)) == future.reviews[1]
    assert next_review(future, D4) is None
    # A floor that acts: index 3,00 at boundary 2 → 5,00, first cap 10,80, floor 9,00 → 10,80
    assert build(arm(), rates=[RateEntry(D2, "index", D("3"))]).installments[2].rate == D("10.80")
    # A rate row replaces the result (no caps)
    direct = build(arm(), rates=[RateEntry(D2, "rate", D("20"))])
    assert direct.installments[2].rate == D("20")


# ---------------------------------------------------------------- 5.13.5 F: European variable


def test_example_f_european_variable() -> None:
    """Spread 0,50, floor 1,00, cap 6,00: index −0,30 → 0,20 → 1,00 (floor); 3,10 → 3,60;
    7,00 → 6,00 (cap); a `rate` row of 2,25 → 2,25. Reviews every 3 months from the signing."""
    t = terms(
        n_payments=12,
        rate_type="variable",
        fixed_months=0,
        review_months=3,
        spread=D("0.50"),
        floor=D("1.00"),
        cap=D("6.00"),
        initial_rate=D("3.00"),
    )
    assert review_boundaries(t, 12) == [3, 6, 9]
    rates = [
        RateEntry(installment_date(t, 3), "index", D("-0.30")),
        RateEntry(installment_date(t, 6), "index", D("3.10")),
        RateEntry(installment_date(t, 9), "index", D("7.00")),
        RateEntry(installment_date(t, 10), "rate", D("2.25")),
    ]
    s = build(t, rates=rates)
    by_seq = {x.seq: x.rate for x in s.installments}
    assert (by_seq[4], by_seq[7], by_seq[10], by_seq[11]) == (
        D("1.00"),
        D("3.60"),
        D("6.00"),
        D("2.25"),
    )
    assert by_seq[3] == D("3.00")
    assert s.installments[-1].balance_after == 0


# ---------------------------------------------------------------- criterion 5: rates and limits


def test_rates_and_limits() -> None:
    variable = terms(
        n_payments=12, rate_type="variable", fixed_months=0, review_months=3, spread=D("5")
    )
    cases: list[tuple[LoanTerms, list[RateEntry], str]] = [
        (variable, [RateEntry(installment_date(variable, 2), "index", D(1))], "E_LOAN_RATE_DATE"),
        (variable, [RateEntry(date(2025, 4, 2), "rate", D(1))], "E_LOAN_RATE_DATE"),
        (terms(), [RateEntry(D2, "index", D(1))], "E_LOAN_RATE_DATE"),  # fixed: no index
        (variable, [RateEntry(installment_date(variable, 3), "index", D(99))], "E_LOAN_RATE_RANGE"),
        (terms(), [RateEntry(D2, "rate", D("100.01"))], "E_LOAN_RATE_RANGE"),
        (terms(), [RateEntry(date(2025, 8, 1), "rate", D(3))], "E_LOAN_RATE_DATE"),  # after N
    ]
    for t, rates, code in cases:
        with pytest.raises(LoanError) as err:
            build(t, rates=rates)
        assert err.value.code == code, (rates, code)
    # the future reviews use the last rate: never a forecast index
    s = build(variable, today=date(2024, 1, 1))
    assert {x.rate for x in s.installments} == {D(12)}
    assert all(r.status == "future" for r in s.reviews)


def test_system_parameters() -> None:
    caps = {"arm_initial_cap": D(2), "arm_periodic_cap": D(1), "arm_lifetime_cap": D(5)}
    mixed = {"rate_type": "mixed", "fixed_months": 2, "review_months": 2, "spread": D(2)}
    bad = [
        terms(system="us_fixed", frequency="quarterly", first_payment_on=date(2025, 4, 1)),
        terms(system="us_fixed", day_count="act_365"),
        terms(system="us_fixed", **mixed),
        terms(system="us_arm", **mixed),  # without caps
        terms(system="us_arm", **caps),  # fixed rate
        terms(system="us_arm", cap=D(9), **mixed, **caps),  # cap_pct not in us_arm
        terms(system="us_arm", day_count="act_360", **mixed, **caps),
        terms(system="french", **caps),
        terms(system="us_arm", **mixed, **{**caps, "arm_lifetime_cap": D(21)}),
    ]
    for t in bad:
        with pytest.raises(LoanError) as err:
            build(t)
        assert err.value.code == "E_LOAN_SYSTEM_PARAMS"
    assert build(terms(system="us_arm", **mixed, **caps)).installments[-1].balance_after == 0


def test_term_limits_and_other_rules() -> None:
    build(terms(n_payments=600))  # accepted
    rejected = [
        (terms(n_payments=601), "E_LOAN_TERM"),
        (
            terms(n_payments=201, frequency="quarterly", first_payment_on=date(2025, 4, 1)),
            "E_LOAN_TERM",
        ),
        (terms(n_payments=0), "E_LOAN_TERM"),
        (terms(first_payment_on=date(2025, 1, 1)), "E_LOAN_FIRST_PAYMENT"),
        (terms(first_payment_on=date(2025, 3, 2)), "E_LOAN_FIRST_PAYMENT"),
        (terms(principal=D("10000.001")), "E_LOAN_AMOUNT_SCALE"),
        (terms(initial_rate=D("-10.01")), "E_LOAN_RATE_RANGE"),
        (terms(spread=D(1)), "E_LOAN_TERM"),  # fixed with a spread
        (terms(rate_type="mixed", fixed_months=0, review_months=1, spread=D(1)), "E_LOAN_TERM"),
        (
            terms(rate_type="variable", fixed_months=6, review_months=1, spread=D(1)),
            "E_LOAN_TERM",
        ),  # fixed_months ≥ n × s
        (
            terms(
                rate_type="variable",
                fixed_months=1,
                review_months=1,
                spread=D(1),
                floor=D(5),
                cap=D(4),
            ),
            "E_LOAN_RATE_RANGE",
        ),
    ]
    for t, code in rejected:
        with pytest.raises(LoanError) as err:
            build(t)
        assert err.value.code == code, (t, code)
    build(terms(first_payment_on=date(2025, 3, 1)))  # = add_months(d0, 2 s): accepted
    too_many = [
        RateEntry(installment_date(terms(n_payments=600), k), "rate", D(1)) for k in range(1, 602)
    ]
    with pytest.raises(LoanError) as err:
        build(terms(n_payments=600), rates=too_many)
    assert err.value.code == "E_LOAN_ENTRIES_LIMIT"


def test_negative_amortization() -> None:
    """act/365 at 100 % over 600 months: A = q(B × i / (1 − (1 + i)^(−600))) with i = 1/12 is
    about B × 0,083333, while I1 = q(B × 31 / 365) ≈ B × 0,084932 > A: C1 < 0."""
    t = terms(n_payments=600, initial_rate=D(100), day_count="act_365")
    with pytest.raises(LoanError) as err:
        build(t)
    assert err.value.code == "E_LOAN_NEGATIVE_AMORTIZATION"
    assert err.value.detail == {"seq": 1}


def test_negative_rates_amortize() -> None:
    s = build(terms(initial_rate=D("-1")))
    assert all(x.interest <= 0 for x in s.installments)
    assert s.installments[-1].balance_after == 0


def test_zero_rate() -> None:
    s = build(terms(initial_rate=D(0)))
    assert [x.payment for x in s.installments] == [D("1666.67")] * 5 + [D("1666.65")]


def test_outstanding_by_date() -> None:
    s = build(terms())
    assert outstanding(s, date(2024, 12, 31)) == 0
    assert outstanding(s, date(2025, 1, 1)) == D("10000.00")
    assert outstanding(s, date(2025, 1, 31)) == D("10000.00")
    assert outstanding(s, date(2025, 2, 1)) == D("8374.52")
    assert outstanding(s, date(2025, 7, 1)) == 0
    assert outstanding(s, date(2040, 1, 1)) == 0


def test_six_hundred_installments_reviews_and_events_in_200_ms() -> None:
    """Criterion 5: 600 monthly installments with a review at every boundary (599, the most that
    fit: j = 1 … 599) and 600 events (a grace of 1 at the signing and 599 prepayments)."""
    t = terms(
        principal=D("500000.00"),
        n_payments=600,
        rate_type="variable",
        fixed_months=1,
        review_months=1,
        spread=D("1.00"),
        initial_rate=D("3.00"),
    )
    dates = installment_dates(t, 600)
    rates = [RateEntry(dates[j - 1], "index", D(j % 5)) for j in range(1, 600)]
    events = [event("grace", t.signed_on, 1, eid=0)] + [
        prepayment(dates[j - 1], "1.00", "reduce_payment", eid=j) for j in range(1, 600)
    ]
    build(t, rates, events)  # warm up
    best = min(_timed(lambda: build(t, rates, events)) for _ in range(3))
    s = build(t, rates, events)
    assert len(s.reviews) >= 1
    assert (
        sum((x.principal for x in s.installments), D(0))
        + sum((e.principal for e in s.events), D(0))
        == t.principal
    )
    assert best < 0.2, best


def _timed(fn: Any) -> float:
    start = time.perf_counter()
    fn()
    return time.perf_counter() - start


# ---------------------------------------------------------------- criterion 4: properties


@st.composite
def loans(draw: st.DrawFn) -> tuple[LoanTerms, list[RateEntry], list[LoanEventRow]]:
    """A loan within the limits with some reviews and events (invented)."""
    system = draw(st.sampled_from(["french", "german", "bullet", "us_fixed", "us_arm"]))
    if system in ("us_fixed", "us_arm"):
        frequency, day_count = "monthly", "30_360"
    else:
        frequency = draw(st.sampled_from(["monthly", "quarterly", "semiannual", "annual"]))
        day_count = draw(st.sampled_from(["30_360", "act_365", "act_360"]))
    s = step_months(frequency)  # type: ignore[arg-type]
    n = draw(st.integers(1, min(360, 600 // s)))
    rate_type = {"us_fixed": "fixed", "us_arm": "mixed"}.get(
        system, draw(st.sampled_from(["fixed", "variable", "mixed"]))
    )
    top = 8 if day_count != "30_360" else 15
    initial = D(draw(st.integers(-100, top * 100))) / 100
    signed = date(2020, 1, 1) + timedelta(days=draw(st.integers(0, 2000)))
    shift = draw(st.sampled_from([0, 0, 0, -3, -17, 1, 9]))  # regular, or an irregular first
    first = max(add_months(signed, s) + timedelta(days=shift), signed + timedelta(days=1))
    kw: dict[str, Any] = {
        "id": 7,
        "currency": "EUR",
        "principal": D(draw(st.integers(100_00, 1_000_000_00))) / 100,
        "signed_on": signed,
        "first_payment_on": first,
        "n_payments": n,
        "frequency": frequency,
        "system": system,
        "day_count": day_count,
        "rate_type": rate_type,
        "initial_rate": initial,
        "spread": None,
        "fixed_months": None,
        "review_months": None,
        "floor": None,
        "cap": None,
        "arm_initial_cap": None,
        "arm_periodic_cap": None,
        "arm_lifetime_cap": None,
    }
    if rate_type != "fixed" and n >= 2:
        fm = s * draw(st.integers(0 if rate_type == "variable" else 1, n - 1))
        kw.update(
            fixed_months=fm,
            review_months=s * draw(st.integers(1, max(1, 120 // s))),
            spread=D(draw(st.integers(0, 300))) / 100,
        )
        if system == "us_arm":
            kw.update(arm_initial_cap=D(2), arm_periodic_cap=D(1), arm_lifetime_cap=D(5))
        elif draw(st.booleans()):
            kw.update(floor=D(0), cap=D(top))
    elif rate_type != "fixed":
        kw["rate_type"] = "fixed"
        if system == "us_arm":
            kw["system"] = "us_fixed"
    t = LoanTerms(**kw)
    rates: list[RateEntry] = []
    events: list[LoanEventRow] = []
    if n < 6:
        return t, rates, events
    half = n // 2
    reviews = review_boundaries(t, half)
    for j in reviews:
        if draw(st.booleans()):
            kind: Literal["index", "rate"] = draw(st.sampled_from(["index", "index", "rate"]))
            rates.append(
                RateEntry(
                    installment_date(t, j), kind, D(draw(st.integers(0, (top - 3) * 100))) / 100
                )
            )
    if t.rate_type == "fixed":
        for j in sorted(set(draw(st.lists(st.integers(1, half), max_size=3)))):
            rates.append(
                RateEntry(installment_date(t, j), "rate", D(draw(st.integers(0, top * 100))) / 100)
            )
    spots = sorted(set(draw(st.lists(st.integers(1, half), max_size=4))))
    taken = -10
    for eid, j in enumerate(spots, 1):
        if j - taken < 4:
            continue
        event_kind = draw(st.sampled_from(["prepayment", "prepayment", "grace"]))
        if event_kind == "grace" and t.system != "bullet":
            events.append(event("grace", installment_date(t, j), draw(st.integers(1, 3)), eid))
            taken = j + 3
        else:
            amount = max(D("0.01"), q2(t.principal / 20 * D(draw(st.integers(1, 100))) / 100))
            mode = (
                "reduce_payment"
                if t.system == "bullet"
                else draw(st.sampled_from(["reduce_payment", "reduce_term"]))
            )
            events.append(prepayment(installment_date(t, j), str(amount), mode, "1.00", eid))
            taken = j
    if draw(st.booleans()) and spots and t.system != "bullet":
        j = max(max(spots), taken) + 1
        if j < n - 1:
            p = max(1, min(600 // s - j, n - j + draw(st.integers(-2, 5))))
            events.append(event("novation", installment_date(t, j), p, 99))
    return t, rates, events


def built(case: tuple[LoanTerms, list[RateEntry], list[LoanEventRow]]) -> Schedule:
    t, rates, events = case
    try:
        return build(t, rates, events)
    except LoanError as err:
        if err.code in (
            "E_LOAN_NEGATIVE_AMORTIZATION",
            "E_LOAN_EVENT_CONFLICT",
            "E_LOAN_RATE_DATE",
        ):
            reject()
        raise


def balances_before(s: Schedule) -> list[D]:
    """B_{k−1} of each installment: the previous balance minus a prepayment on its boundary."""
    prepaid = {e.after_seq: e.principal for e in s.events if e.kind == "prepayment"}
    out: list[D] = []
    balance = s.terms.principal
    for x in s.installments:
        balance -= prepaid.get(x.seq - 1, D(0))
        out.append(balance)
        balance = x.balance_after
    return out


@PROPERTY
@given(case=loans())
def test_schedule_invariants(case: tuple[LoanTerms, list[RateEntry], list[LoanEventRow]]) -> None:
    s = built(case)
    t = s.terms
    prepaid = sum((e.principal for e in s.events if e.kind == "prepayment"), D(0))
    assert sum((x.principal for x in s.installments), D(0)) + prepaid == t.principal
    assert s.installments[-1].balance_after == 0 or s.cancelled_on is not None
    assert all(x.balance_after >= 0 and x.principal >= 0 for x in s.installments)
    assert all(x.payment == x.principal + x.interest for x in s.installments)
    assert len(s.installments) <= 600
    # each I_k recomputed independently: q(B_{k−1} × r_k × f_k), plus X1 in an irregular 1st
    step = step_months(t.frequency)
    regular = t.first_payment_on == add_months(t.signed_on, step)
    for x, before in zip(s.installments, balances_before(s), strict=True):
        r = x.rate / 100
        if x.seq == 1:
            start = t.signed_on if regular else add_months(x.due, -step)
        else:
            start = installment_date(t, x.seq - 1)
        num, den = (
            (D(step), D(12))
            if t.day_count == "30_360"
            else (D((x.due - start).days), D(365 if t.day_count == "act_365" else 360))
        )
        expected = q2(before * r * num / den)  # dividing last: an exact half cent stays exact
        if x.seq == 1 and not regular:
            if t.day_count == "30_360":
                a_num, a_den = D(days_30e_360(t.signed_on, x.due)), D(360)
            else:
                a_num = D((x.due - t.signed_on).days)
                a_den = D(365 if t.day_count == "act_365" else 360)
            expected += q2(t.principal * r * a_num / a_den) - q2(before * r * num / den)
        assert x.interest == expected
    # constant payment (French), principal (German) or zero principal (bullet) between changes
    changes = (
        {e.after_seq for e in s.events}
        | {boundary_of(t, r.effective_from) for r in case[1]}
        | {r.after_seq for r in s.reviews}
    )
    last = s.installments[-1].seq
    for a, b in zip(s.installments, s.installments[1:], strict=False):
        if a.grace or b.grace or a.seq in changes or b.seq == last or a.seq == 1:
            continue
        if t.system in ("french", "us_fixed", "us_arm"):
            assert a.payment == b.payment
        elif t.system == "german":
            assert a.principal == b.principal
    if t.system == "bullet":
        assert all(x.principal == 0 for x in s.installments[:-1])
    # D(d) never grows from the signing and is P0 on it
    steps = [outstanding(s, x.due) for x in s.installments]
    assert outstanding(s, t.signed_on) == t.principal
    assert all(a >= b for a, b in zip([t.principal, *steps], steps, strict=False))


@PROPERTY
@given(case=loans(), seed=st.integers(0, 2**16))
def test_order_of_rows_does_not_matter(
    case: tuple[LoanTerms, list[RateEntry], list[LoanEventRow]], seed: int
) -> None:
    s = built(case)
    t, rates, events = case
    rng = random.Random(seed)
    shuffled_rates, shuffled_events = list(rates), list(events)
    rng.shuffle(shuffled_rates)
    rng.shuffle(shuffled_events)
    assert build(t, shuffled_rates, shuffled_events) == s


@PROPERTY
@given(case=loans(), pick=st.integers(0, 50))
def test_a_change_at_boundary_j_keeps_installments_up_to_j(
    case: tuple[LoanTerms, list[RateEntry], list[LoanEventRow]], pick: int
) -> None:
    s = built(case)
    t, rates, events = case
    entries: list[tuple[str, int]] = [("rate", k) for k in range(len(rates))]
    entries += [("event", k) for k in range(len(events))]
    if not entries:
        return
    kind, index = entries[pick % len(entries)]
    if kind == "rate":
        j = boundary_of(t, rates[index].effective_from)
        fewer_rates, fewer_events = rates[:index] + rates[index + 1 :], events
    else:
        j = boundary_of(t, events[index].on)
        fewer_rates, fewer_events = rates, events[:index] + events[index + 1 :]
    try:
        other = build(t, fewer_rates, fewer_events)
    except LoanError:
        return  # a later row no longer fits (e.g. after a shorter term)
    assert j is not None
    assert other.installments[:j] == s.installments[:j]


@PROPERTY
@given(
    principal=st.integers(1000_00, 500_000_00),
    n=st.integers(6, 360),
    rate=st.integers(0, 1200),
    system=st.sampled_from(["french", "german"]),
    where=st.integers(1, 1000),
    share=st.integers(1, 99),
)
def test_prepayment_modes(
    principal: int, n: int, rate: int, system: str, where: int, share: int
) -> None:
    """reduce_term never increases N nor the total interest against not prepaying;
    reduce_payment does not change N.

    Exception (documented): each payment is rounded to the cent, so the overpayment can add up to
    0,005 × Σ_{k<m} (1 + i)^k; when that exceeds the payment itself, the French rule «A − I_k ≥
    B_{k−1} is the last installment» (5.13.4) ends the loan an installment early, with or without
    a prepayment. N is compared only when the payments are larger than that bound."""
    t = terms(principal=D(principal) / 100, n_payments=n, initial_rate=D(rate) / 100, system=system)
    plain = build(t)
    j = 1 + where % (n - 2)
    balance = plain.installments[j - 1].balance_after
    amount = q2(balance * share / 100)
    if amount <= 0 or amount >= balance:
        return
    on = installment_date(t, j)
    term = build(t, events=[prepayment(on, str(amount), "reduce_term")])
    payment = build(t, events=[prepayment(on, str(amount), "reduce_payment")])
    total = sum((x.interest for x in plain.installments), D(0))
    assert len(term.installments) <= len(plain.installments)
    assert sum((x.interest for x in term.installments), D(0)) <= total
    i = D(rate) / 100 / 100 / 12
    drift = D("0.005") * sum(((1 + i) ** k for k in range(n)), D(0))
    if min(plain.installments[0].payment, payment.installments[j].payment) > drift:
        assert len(payment.installments) == len(plain.installments)
