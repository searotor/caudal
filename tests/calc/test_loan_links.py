"""Loan installments ↔ charges (SPEC 5.13.7; row 8c of 13, the pure parts of criterion 7).

Hand example of SPEC 5.13.7: loan A (100 000,00, 240 monthly installments of 554,60 on day 1,
3 % fixed, French), charge account C. Everything invented.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from decimal import Decimal as D
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.core.calc.loan_links import (
    LOAN_LINK_SCAN_MAX,
    LoanDue,
    LoanLinkResult,
    LoanSplit,
    check_link_range,
    find_loan_links,
    loan_dues,
    loan_link_relation,
    resplit_links,
    scan_window,
    split_payment,
)
from app.core.calc.loans import LoanEventRow, RateEntry, build_schedule
from app.core.calc.model import LoanError, MovementRow
from app.core.types import MovementType
from tests.calc.test_loans import loan_a, terms

PROPERTY = settings(max_examples=1000, deadline=None, suppress_health_check=[HealthCheck.too_slow])
C = 1  # charge account
SCHEDULE = build_schedule(loan_a("french"), [], [], date(2030, 1, 1))


def mov(mid: int, on: str, amount: str, **kw: Any) -> MovementRow:
    base: dict[str, Any] = {
        "id": mid,
        "account_id": C,
        "instrument_id": None,
        "type": MovementType.WITHDRAWAL,
        "trade_date": date.fromisoformat(on),
        "seq": 0,
        "units": None,
        "price": None,
        "amount": D(amount),
        "currency": "EUR",
        "amount_base": None,
        "fee": None,
        "tax": None,
        "cost_override": None,
        "cash_account_id": None,
        "transfer_peer_id": None,
    }
    base.update(kw)
    return MovementRow(**base)


ROWS = [
    mov(1, "2025-02-03", "-554.60"),
    mov(2, "2025-03-03", "-560.10"),
    mov(3, "2025-03-05", "-20.00"),
    mov(4, "2025-03-31", "-554.60"),
    mov(5, "2025-04-02", "-554.60"),
]


def dues() -> list[LoanDue]:
    return loan_dues(SCHEDULE, C, date(2025, 2, 1), date(2025, 4, 30))


def test_example_of_5_13_7() -> None:
    """Installment 1 (2025-02-01, 554,60, C1 304,60) ↔ 2025-02-03 −554,60: proposal, split
    304,60 / 250,00 / 0. Installment 2 (C2 305,36) ↔ 2025-03-03 −560,10: proposal (5,50 ≤
    0,15 × 554,60 = 83,19) with W_LOAN_PAYMENT_DIFFERS, split 305,36 / 254,74 / 0; −20,00 fails
    the amount. Installment 3 ↔ 2025-03-31 and 2025-04-02: ambiguous; dismissing the first
    turns the other into a proposal."""
    found = dues()
    assert [(d.seq, d.due, d.expected, d.principal) for d in found] == [
        (1, date(2025, 2, 1), D("554.60"), D("304.60")),
        (2, date(2025, 3, 1), D("554.60"), D("305.36")),
        (3, date(2025, 4, 1), D("554.60"), D("306.12")),
    ]
    result = find_loan_links(found, ROWS)
    assert not result.truncated
    assert [(p.due.seq, p.movement_id, p.days, p.differs) for p in result.proposals] == [
        (1, 1, 2, False),
        (2, 2, 2, True),
    ]
    [ambiguous] = result.ambiguous
    assert ambiguous.due.seq == 3
    assert [c.movement_id for c in ambiguous.candidates] == [4, 5]
    assert split_payment(found[0], D("554.60")) == LoanSplit(D("304.60"), D("250.00"), D("0.00"))
    assert split_payment(found[1], D("560.10")) == LoanSplit(D("305.36"), D("254.74"), D("0.00"))
    after = find_loan_links(found, ROWS, dismissed={(found[2].key, 4)})
    assert [(p.due.seq, p.movement_id) for p in after.proposals] == [(1, 1), (2, 2), (3, 5)]
    assert after.ambiguous == ()
    # linked dues and movements are left out
    linked = find_loan_links(found, ROWS, linked_dues={found[0].key}, linked_movements={2})
    assert [p.due.seq for p in linked.proposals] == []
    assert [a.due.seq for a in linked.ambiguous] == [3]


def test_each_condition() -> None:
    due = dues()[0]  # 2025-02-01, 554,60
    ok = mov(9, "2025-02-08", "-554.60")
    assert loan_link_relation(due, ok) is not None  # 7 days
    assert loan_link_relation(due, mov(9, "2025-02-09", "-554.60")) is None  # 8 days
    assert loan_link_relation(due, mov(9, "2025-01-25", "-554.60")) is not None  # −7 days
    assert loan_link_relation(due, mov(9, "2025-01-24", "-554.60")) is None
    assert loan_link_relation(due, mov(9, "2025-02-01", "-637.79")) is not None  # +15 %
    assert loan_link_relation(due, mov(9, "2025-02-01", "-637.80")) is None
    assert loan_link_relation(due, mov(9, "2025-02-01", "-471.41")) is not None  # −15 %
    assert loan_link_relation(due, mov(9, "2025-02-01", "-471.40")) is None
    contribution = mov(9, "2025-02-01", "554.60", type=MovementType.CONTRIBUTION)
    assert loan_link_relation(due, contribution) is None
    assert loan_link_relation(due, mov(9, "2025-02-01", "-554.60", instrument_id=3)) is None
    assert loan_link_relation(due, mov(9, "2025-02-01", "-554.60", account_id=2)) is None
    assert loan_link_relation(due, mov(9, "2025-02-01", "-554.60", currency="USD")) is None
    # a ≥ C_k: an invented due whose principal is most of the payment
    tight = LoanDue(
        1, "installment", 240, date(2025, 2, 1), D("100.00"), D("95.00"), D(0), C, "EUR"
    )
    assert loan_link_relation(tight, mov(9, "2025-02-01", "-94.99")) is None
    assert loan_link_relation(tight, mov(9, "2025-02-01", "-95.00")) is not None
    assert split_payment(tight, D("94.99")) is None
    # exclusivity with planned_link, movement_match and manual income categories: the caller
    # passes those movements in `linked_movements`
    assert find_loan_links([due], [ok], linked_movements={9}).proposals == ()
    assert len(find_loan_links([due], [ok]).proposals) == 1


def test_prepayment_dues_and_split() -> None:
    """Loan B with a prepayment of 2 732,79 and fee 27,33 at boundary 2: the due is X + F =
    2 760,12; a charge of 2 760,12 splits into 2 732,79 / 0 / 27,33; a charge below X + F does
    not relate."""
    event = LoanEventRow(
        7, "prepayment", date(2025, 3, 1), D("2732.79"), D("27.33"), "reduce_payment", None
    )
    s = build_schedule(terms(), [], [event], date(2030, 1, 1))
    [pre] = [
        d for d in loan_dues(s, C, date(2025, 3, 1), date(2025, 3, 1)) if d.kind == "prepayment"
    ]
    assert (pre.seq, pre.expected, pre.principal, pre.fee) == (
        7,  # the id of the event: there may be several in a period
        D("2760.12"),
        D("2732.79"),
        D("27.33"),
    )
    assert split_payment(pre, D("2760.12")) == LoanSplit(D("2732.79"), D("0.00"), D("27.33"))
    assert loan_link_relation(pre, mov(9, "2025-03-01", "-2760.11")) is None
    assert loan_link_relation(pre, mov(9, "2025-03-01", "-2800.00")) is not None


def test_truncation_and_range() -> None:
    many = [mov(n, "2025-02-01", "-1.00") for n in range(LOAN_LINK_SCAN_MAX + 1)]
    assert find_loan_links(dues(), many) == LoanLinkResult((), (), True)
    assert find_loan_links(dues(), ROWS, pair_budget=1).truncated
    check_link_range(date(2024, 1, 1), date(2024, 1, 1) + timedelta(days=730))  # 731 days
    with pytest.raises(LoanError) as err:
        check_link_range(date(2024, 1, 1), date(2024, 1, 1) + timedelta(days=731))
    assert err.value.code == "E_LOAN_LINK_RANGE"
    assert scan_window(date(2025, 2, 1), date(2025, 2, 28)) == (
        date(2025, 1, 18),
        date(2025, 3, 14),
    )


def test_resplit_after_a_change() -> None:
    """A rate change of loan A from boundary 1 changes the split of installment 2 and keeps that
    of installment 1; a link whose due disappears is a conflict."""
    found = {d.key: d for d in dues()}
    links = [
        ((1, "installment", 1), D("554.60")),
        ((1, "installment", 2), D("560.10")),
        ((1, "installment", 999), D("554.60")),
    ]
    new = build_schedule(
        loan_a("french"), [RateEntry(date(2025, 2, 1), "rate", D(4))], [], date(2030, 1, 1)
    )
    new_dues = loan_dues(new, C, date(2025, 1, 1), date(2025, 6, 1))
    applied, conflicts = resplit_links(links, new_dues)
    assert conflicts == [(1, "installment", 999)]
    one, two = applied[(1, "installment", 1)], applied[(1, "installment", 2)]
    assert one[1] == split_payment(found[(1, "installment", 1)], D("554.60"))
    assert two[1] != split_payment(found[(1, "installment", 2)], D("560.10"))
    assert two[1].principal == new.installments[1].principal
    assert two[1].principal + two[1].interest == D("560.10")


# ---------------------------------------------------------------- properties


@st.composite
def books(draw: st.DrawFn) -> tuple[list[LoanDue], list[MovementRow]]:
    n_dues = draw(st.integers(0, 12))
    found: list[LoanDue] = []
    for k in range(1, n_dues + 1):
        expected = D(draw(st.integers(5000, 20000))) / 100
        principal = (expected * D(draw(st.integers(0, 100))) / 100).quantize(D("0.01"))
        found.append(
            LoanDue(
                draw(st.sampled_from([1, 2])),
                "installment",
                k,
                date(2025, 1, 1) + timedelta(days=draw(st.integers(0, 120))),
                expected,
                principal,
                D(0),
                C,
                "EUR",
            )
        )
    rows = [
        mov(
            n,
            (date(2025, 1, 1) + timedelta(days=draw(st.integers(-10, 130)))).isoformat(),
            str(-D(draw(st.integers(1, 25000))) / 100),
            account_id=draw(st.sampled_from([C, C, C, 2])),
        )
        for n in range(1, draw(st.integers(0, 30)) + 1)
    ]
    return found, rows


@PROPERTY
@given(book=books(), seed=st.integers(0, 2**16))
def test_matching_properties(book: tuple[list[LoanDue], list[MovementRow]], seed: int) -> None:
    found, rows = book
    result = find_loan_links(found, rows)
    by_id = {r.id: r for r in rows}
    for p in result.proposals:
        relation = loan_link_relation(p.due, by_id[p.movement_id])
        assert relation is not None
        assert relation.days == p.days
    assert len({p.movement_id for p in result.proposals}) == len(result.proposals)
    assert len({p.due.key for p in result.proposals}) == len(result.proposals)
    proposed = {p.movement_id for p in result.proposals}
    for a in result.ambiguous:
        assert 1 <= len(a.candidates) <= 5
        assert not proposed & {c.movement_id for c in a.candidates}
    rng = random.Random(seed)
    shuffled_dues, shuffled_rows = list(found), list(rows)
    rng.shuffle(shuffled_dues)
    rng.shuffle(shuffled_rows)
    other = find_loan_links(shuffled_dues, shuffled_rows)
    assert _key(other) == _key(result)


def _key(r: LoanLinkResult) -> tuple[list[Any], list[Any]]:
    return (
        sorted((p.due.key, p.movement_id) for p in r.proposals),
        sorted((a.due.key, tuple(c.movement_id for c in a.candidates)) for a in r.ambiguous),
    )


def test_the_concept_of_the_installments_already_linked_is_preferred() -> None:
    """0.1.0.dev12: installment 3 has two candidates (2025-03-31 and 2025-04-02). With the
    concept of the installments already linked, only the charge with that concept stays."""
    found = dues()
    loan = found[0].loan_id
    concepts = {
        1: "recibo prestamo inventado",
        4: "pago con tarjeta",
        5: "recibo prestamo inventado",
    }
    known = {loan: {"recibo prestamo inventado"}}
    plain = find_loan_links(found, ROWS)
    assert [a.due.seq for a in plain.ambiguous] == [3]
    result = find_loan_links(found, ROWS, known_concepts=known, concepts=concepts)
    assert not result.ambiguous
    assert {(p.due.seq, p.movement_id) for p in result.proposals} >= {(3, 5)}
    # another charge of the same loan with another concept (a fee) is not preferred: a doubt
    fee = {**concepts, 5: "comision prestamo inventado"}
    doubt = find_loan_links(found, ROWS, known_concepts=known, concepts=fee)
    assert [a.due.seq for a in doubt.ambiguous] == [3]
    # without a known concept for the loan nothing changes
    assert find_loan_links(found, ROWS, known_concepts={}, concepts=concepts) == plain
