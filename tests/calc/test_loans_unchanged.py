"""Loans without a prepayment between two installments are exactly as before (SPEC 16.3.12, 3.y).

`loans_1_0_2.py` holds one digest per random loan (fixed seed), written with the calculation of
version 1.0.2, before prepayments between installments existed: the schedule, the events, the
reviews, the totals by year, the warnings and the debt of every day, or the error code. It must not
be written again: a difference here means that an existing loan would change.

The prepayments inside a grace are left out: they used to be refused and are now valid (3.12).
The one declared change is a grace that starts after the signing: 1.0.2 did not work out the payment
again when it ended, against SPEC 5.13.4, and left what was missing for the last installment.
"""

from __future__ import annotations

import hashlib
import random
from collections.abc import Iterator
from datetime import date, timedelta
from decimal import Decimal as D
from typing import Any, Literal

from app.core.calc.cashflow import add_months, month_end
from app.core.calc.loans import (
    LoanEventRow,
    LoanTerms,
    RateEntry,
    Schedule,
    build_schedule,
    end_date,
    installment_date,
    outstanding,
    review_boundaries,
    step_months,
)
from app.core.calc.model import LoanError
from tests.calc.loans_1_0_2 import DIGESTS

SEED = 20261227
CASES = 600
TODAY = date(2024, 6, 15)

Case = tuple[LoanTerms, list[RateEntry], list[LoanEventRow]]


def _cents(rng: random.Random, low: int, high: int) -> D:
    return D(rng.randint(low, high)) / 100


def _terms(rng: random.Random) -> LoanTerms:
    system = rng.choice(["french", "french", "german", "bullet", "us_fixed", "us_arm"])
    us = system in ("us_fixed", "us_arm")
    frequency: Any = "monthly" if us else rng.choice(["monthly", "monthly", "quarterly", "annual"])
    s = step_months(frequency)
    n = rng.randint(2, min(120, 600 // s))
    day_count = "30_360" if us else rng.choice(["30_360", "act_365", "act_360"])
    signed = date(2019, 1, 1) + timedelta(days=rng.randint(0, 2000))
    first = add_months(signed, s) + timedelta(days=rng.choice([0, 0, -9, 4, 17]))
    end_of_month = rng.random() < 0.2
    kw: dict[str, Any] = {
        "rate_type": "fixed",
        "spread": None,
        "fixed_months": None,
        "review_months": None,
        "floor": None,
        "cap": None,
        "arm_initial_cap": None,
        "arm_periodic_cap": None,
        "arm_lifetime_cap": None,
    }
    if system == "us_arm" or (system != "us_fixed" and rng.random() < 0.4):
        kw.update(
            rate_type="mixed",
            spread=_cents(rng, 0, 250),
            fixed_months=s * rng.randint(1, n - 1),
            review_months=s * rng.randint(1, max(1, 24 // s)),
        )
        if system == "us_arm":
            kw.update(arm_initial_cap=D(2), arm_periodic_cap=D(1), arm_lifetime_cap=D(5))
        elif rng.random() < 0.5:
            kw.update(floor=D("0.50"), cap=D(6))
    return LoanTerms(
        id=1,
        currency="EUR",
        principal=_cents(rng, 1_000_00, 400_000_00),
        signed_on=signed,
        first_payment_on=month_end(first) if end_of_month else first,
        n_payments=n,
        frequency=frequency,
        system=system,  # type: ignore[arg-type]
        day_count=day_count,  # type: ignore[arg-type]
        initial_rate=_cents(rng, 0, 900),
        month_end=end_of_month,
        grace_day_count=rng.choice([None, None, "act_360"]),
        **kw,
    )


def _case(rng: random.Random) -> Case:
    t = _terms(rng)
    n = t.n_payments
    rates: list[RateEntry] = []
    for j in review_boundaries(t, n):
        if rng.random() < 0.6:
            kind: Literal["index", "rate"] = rng.choice(["index", "rate"])
            rates.append(RateEntry(installment_date(t, j), kind, _cents(rng, 0, 500)))
    if t.rate_type == "fixed" and rng.random() < 0.3:
        j = rng.randint(1, n - 1)
        rates.append(RateEntry(installment_date(t, j), "rate", _cents(rng, 0, 900)))
    events: list[LoanEventRow] = []
    grace = range(0)  # boundaries strictly inside a grace
    if t.system != "bullet" and n > 4 and rng.random() < 0.4:
        first = rng.choice([0, 0, rng.randint(1, n - 3)])
        g = rng.randint(1, min(12, n - first - 2))
        events.append(
            LoanEventRow(1, "grace", installment_date(t, first), None, None, None, g)
        )  # fmt: skip
        grace = range(first + 1, first + g)
    for j in sorted(rng.sample(range(1, n), min(n - 1, rng.choice([0, 1, 1, 2, 4])))):
        if j in grace:
            continue
        mode: Any = "reduce_payment"
        if t.system != "bullet":
            mode = rng.choice(["reduce_payment", "reduce_term"])
        amount = (t.principal * rng.randint(1, 30) / 100).quantize(D("0.01"))
        events.append(
            LoanEventRow(
                10 + j, "prepayment", installment_date(t, j), amount, _cents(rng, 0, 9000), mode,
                None,
            )
        )  # fmt: skip
    if rng.random() < 0.15:
        j = rng.randint(1, n - 1)
        events.append(
            LoanEventRow(
                2, "novation", installment_date(t, j), None, None, None, rng.randint(1, 40)
            )
        )
    days: set[date] = set()
    for eid in range(rng.choice([0, 0, 0, 1, 2, 3])):
        on = t.signed_on + timedelta(
            days=rng.randint(1, max(1, (installment_date(t, n) - t.signed_on).days // 2))
        )
        if on not in days:
            days.add(on)
            part = (t.principal * rng.randint(5, 33) / 100).quantize(D("0.01"))
            events.append(LoanEventRow(200 + eid, "disbursement", on, part, None, None, None))
    return t, rates, events


def _lines(s: Schedule) -> Iterator[str]:
    for x in s.installments:
        yield (
            f"{x.seq} {x.due} {x.rate} {x.payment} {x.interest} {x.principal} {x.balance_after} "
            f"{x.grace} {x.rate_source}"
        )
    for e in s.events:
        yield (
            f"{e.event_id} {e.after_seq} {e.on} {e.kind} {e.principal} {e.fee} {e.balance_after}"
        )
    for r in s.reviews:
        yield f"{r.after_seq} {r.on} {r.status} {r.rate}"
    for y in s.years:
        yield (
            f"{y.year} {y.payments} {y.interest} {y.principal} {y.prepaid} {y.prepayment_fees}"
        )  # fmt: skip
    yield f"{list(s.warnings)} {s.cancelled_on} {end_date(s)}"
    # the debt of every day: it can only change on the date of a step
    for on in sorted({on for on, _ in s.balance_steps}):
        yield f"{outstanding(s, on - timedelta(days=1))} {outstanding(s, on)}"


def _digest(case: Case) -> str:
    try:
        text = "\n".join(_lines(build_schedule(*case, TODAY)))
    except LoanError as err:
        return err.code
    return hashlib.sha256(text.encode()).hexdigest()[:20]


def _later_grace(case: Case) -> bool:
    terms, _rates, events = case
    return any(e.kind == "grace" and e.on > terms.signed_on for e in events)


def test_no_existing_loan_changes() -> None:
    stored = DIGESTS.split()
    assert len(stored) == CASES
    assert sum(1 for x in stored if not x.startswith("E_")) > CASES / 2  # most of them compute
    rng = random.Random(SEED)
    cases = [_case(rng) for _ in range(CASES)]
    changed = [k for k, case in enumerate(cases) if _digest(case) != stored[k]]
    assert changed  # the declared change is in the sample
    assert [k for k in changed if not _later_grace(cases[k])] == []
