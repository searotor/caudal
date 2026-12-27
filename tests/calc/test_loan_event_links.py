"""Links of the prepayments and disbursements of a loan (SPEC 16.3.11 and 16.3.12; criterion 3.ab
and the pure part of 3.p to 3.s). Everything invented; the figures of the loan are those of
`test_loan_prepayments`, by hand: 6 732,79 owed on 16 March, 33,66 of interest."""

from __future__ import annotations

import random
from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal as D
from typing import Any

from hypothesis import given
from hypothesis import strategies as st

from app.core.calc.loan_links import (
    LOAN_LINK_SCAN_MAX,
    EventLinkResult,
    LoanDue,
    LoanSplit,
    amount_missing,
    eligible_by_hand,
    event_windows,
    find_disbursement_links,
    find_loan_links,
    find_prepayment_links,
    loan_disbursements,
    loan_dues,
    split_event,
)
from app.core.calc.loans import LoanEventRow, build_schedule
from app.core.calc.model import MovementRow
from app.core.types import MovementType
from tests.calc.test_loan_links import PROPERTY, C, mov
from tests.calc.test_loan_prepayments import disb, pre
from tests.calc.test_loans import TODAY, build, terms

FAR = (date(2000, 1, 1), date(2100, 1, 1))
CANCEL = pre("6732.79", fee="60.00", id=7)
THREE = [
    mov(1, "2025-03-16", "-6732.79"),
    mov(2, "2025-03-16", "-33.66"),
    mov(3, "2025-03-18", "-60.00"),
]


def dues(*events: LoanEventRow, loan: int = 1) -> list[LoanDue]:
    return loan_dues(build(terms(id=loan), events=list(events)), C, *FAR)


def only(found: list[LoanDue]) -> LoanDue:
    [due] = [d for d in found if d.kind == "prepayment"]
    return due


def ids(result: EventLinkResult) -> list[tuple[int, ...]]:
    return [p.movement_ids for p in result.proposals]


def entry(mid: int, on: str, amount: str, **kw: Any) -> MovementRow:
    return mov(mid, on, amount, type=MovementType.CONTRIBUTION, **kw)


# ---------------------------------------------------------------- prepayments


def test_the_three_charges_of_the_cancellation() -> None:
    """3.ab: 6 732,79 + 33,66 + 60,00 are proposed together. Principal, interest and fee: an
    expense of 93,66."""
    found = dues(CANCEL)
    due = only(found)
    assert (due.seq, due.expected, due.principal, due.fee) == (
        7, D("6826.45"), D("6732.79"), D("60.00"),
    )  # fmt: skip
    result = find_prepayment_links(found, THREE)
    [option] = result.proposals
    assert (option.movement_ids, option.days, option.differs) == ((1, 2, 3), 2, False)
    assert result.ambiguous == ()
    split = split_event(due, THREE)
    assert split == {
        1: LoanSplit(D("6732.79"), D(0), D(0)),
        2: LoanSplit(D(0), D("33.66"), D(0)),
        3: LoanSplit(D(0), D(0), D("60.00")),
    }
    assert sum((x.interest + x.fee for x in split.values()), D(0)) == D("93.66")


def test_one_charge_and_every_way_of_sharing_it_out() -> None:
    found = dues(CANCEL)
    [whole] = find_prepayment_links(found, [mov(1, "2025-03-23", "-6826.45")]).proposals
    assert (whole.movement_ids, whole.days, whole.differs) == ((1,), 7, False)
    assert ids(find_prepayment_links(found, [mov(1, "2025-03-24", "-6826.45")])) == []  # 8 days
    # X + I and F; X and I + F; X + F and I, all to the cent
    for a, b in (("-6766.45", "-60.00"), ("-6732.79", "-93.66"), ("-6792.79", "-33.66")):
        assert ids(find_prepayment_links(found, [mov(1, "2025-03-16", a), mov(2, "2025-03-16", b)]))
    assert ids(find_prepayment_links(found, [THREE[0], mov(2, "2025-03-16", "-93.65")])) == []
    # of another account, or too far
    other = [*THREE[:2], replace(THREE[2], account_id=2)]
    assert ids(find_prepayment_links(found, other)) == []
    # the amounts of a partial prepayment: 2 000 deducted with a fee of 20
    part = dues(pre("2000.00", "deducted", fee="20.00", id=7))
    assert only(part).expected == D("2020.00")
    rows = [mov(1, "2025-03-16", "-1966.34"), mov(2, "2025-03-16", "-33.66")]
    assert ids(find_prepayment_links(part, [*rows, mov(3, "2025-03-16", "-20.00")])) == [(1, 2, 3)]
    # without interest charged at once there is nothing to pair 33,66 with
    later = dues(pre("2000.00", fee="20.00", id=7))
    rows = [mov(1, "2025-03-16", "-2000.00"), mov(2, "2025-03-16", "-20.00")]
    assert ids(find_prepayment_links(later, rows)) == [(1, 2)]


def test_an_exact_combination_wins_over_a_charge_of_its_own() -> None:
    """2 000 with its 33,66 apart and no fee: 2 033,66 expected. The charge of 2 000 is enough alone
    (at least X, within 15 %), but it is part of the exact pair, so the pair is proposed."""
    found = dues(pre("2000.00", "separate", id=7))
    key = only(found).key
    pair = [mov(1, "2025-03-16", "-2000.00"), mov(2, "2025-03-16", "-33.66")]
    [option] = find_prepayment_links(found, pair).proposals
    assert (option.movement_ids, option.differs) == ((1, 2), False)
    # without the pair, the single charge is an option again, and it differs
    [alone] = find_prepayment_links(found, pair, dismissed={(key, 2)}).proposals
    assert (alone.movement_ids, alone.differs) == ((1,), True)
    # still in doubt: another exact pair, or a valid single charge outside the pair
    for extra, options in (
        (mov(3, "2025-03-17", "-33.66"), [(1, 2), (1, 3)]),
        (mov(3, "2025-03-17", "-2033.66"), [(1, 2), (3,)]),
        (mov(3, "2025-03-17", "-2100.00"), [(1, 2), (3,)]),
    ):
        result = find_prepayment_links(found, [*pair, extra])
        assert result.proposals == ()
        assert [o.movement_ids for o in result.ambiguous[0].options] == options


def test_a_prepayment_is_ambiguous() -> None:
    found = dues(CANCEL)
    twice = find_prepayment_links(found, [*THREE, mov(4, "2025-03-17", "-60.00")])
    assert twice.proposals == ()
    assert [o.movement_ids for o in twice.ambiguous[0].options] == [(1, 2, 4), (1, 2, 3)]
    # dismissing one of the charges leaves the other option; a charge in use is left out
    key = only(found).key
    rows = [*THREE, mov(4, "2025-03-17", "-60.00")]
    assert ids(find_prepayment_links(found, rows, dismissed={(key, 4)})) == [(1, 2, 3)]
    assert ids(find_prepayment_links(found, rows, linked_movements={3})) == [(1, 2, 4)]
    nothing = find_prepayment_links(found, rows, linked_dues={key})
    assert (nothing.proposals, nothing.ambiguous) == ((), ())
    # the same charges for the cancellation of another loan
    both = find_prepayment_links([*found, *dues(CANCEL, loan=2)], THREE)
    assert both.proposals == ()
    assert [a.due.loan_id for a in both.ambiguous] == [1, 2]
    # a charge that is also that of an installment: number 3, on 1 April, is 8 % more than it
    shared = dues(pre("1300.00", on=date(2025, 3, 30), id=7))
    [third] = [d for d in shared if d.kind == "installment" and d.seq == 3]
    charge = [mov(1, "2025-03-31", str(-third.expected))]
    result = find_prepayment_links(shared, charge)
    assert (result.proposals, len(result.ambiguous)) == ((), 1)
    assert find_loan_links(shared, charge).proposals == ()


def test_limits() -> None:
    found = dues(CANCEL)
    many = [mov(n, "2020-01-01", "-1.00") for n in range(LOAN_LINK_SCAN_MAX + 1)]
    assert find_prepayment_links(found, many) == EventLinkResult((), (), True)
    assert find_prepayment_links(found, THREE, pair_budget=2).truncated
    same = [mov(n, "2025-03-16", "-60.00") for n in range(10, 40)]
    assert find_prepayment_links(found, [*THREE, *same], pair_budget=50).truncated


def test_split_of_several_charges() -> None:
    """Prepayment of 2 000 with its 33,66 apart and a fee of 20,00."""
    due = only(dues(pre("2000.00", "separate", fee="20.00")))
    assert due.expected == D("2053.66")

    def split(*amounts: str) -> list[tuple[str, str, str]] | None:
        rows = [mov(n, "2025-03-16", "-" + a) for n, a in enumerate(amounts, 1)]
        out = split_event(due, rows)
        if out is None:
            return None
        return [tuple(f"{v:.2f}" for v in (out[r.id].principal, out[r.id].interest, out[r.id].fee))
                for r in rows]  # type: ignore[misc]  # fmt: skip

    assert split("2053.66") == [("2000.00", "33.66", "20.00")]
    # no charge of the fee alone: after the principal, the fee and then the interest
    assert split("40.00", "2013.66") == [("0.00", "33.66", "6.34"), ("2000.00", "0.00", "13.66")]
    # two charges of 20,00: the nearest is the fee, and with the same date the lowest id
    assert split("20.00", "20.00", "2000.00") == [
        ("0.00", "0.00", "20.00"), ("0.00", "20.00", "0.00"), ("2000.00", "0.00", "0.00"),
    ]  # fmt: skip
    near = [mov(1, "2025-03-18", "-20.00"), mov(2, "2025-03-17", "-20.00"),
            mov(3, "2025-03-16", "-2000.00")]  # fmt: skip
    chosen = split_event(due, near)
    assert chosen is not None
    assert chosen[2].fee == D("20.00")
    # X + F is 2 020,00
    assert split("2019.99") is None
    assert amount_missing(due, [mov(1, "2025-03-16", "-2019.99")]) == D("0.01")
    assert split("2020.00") == [("2000.00", "0.00", "20.00")]


@PROPERTY
@given(
    principal=st.integers(1, 10**8),
    fee=st.integers(0, 10**4),
    amounts=st.lists(st.integers(1, 10**8), min_size=1, max_size=10),
    with_fee=st.booleans(),
    seed=st.integers(0, 2**16),
)
def test_the_parts_add_up(
    principal: int, fee: int, amounts: list[int], with_fee: bool, seed: int
) -> None:
    if with_fee and fee:
        amounts = [*amounts[:9], fee]
    due = LoanDue(1, "prepayment", 7, date(2025, 3, 16), D(principal + fee) / 100,
                  D(principal) / 100, D(fee) / 100, C, "EUR")  # fmt: skip
    rows = [mov(n, f"2025-03-{10 + n}", str(-D(a) / 100)) for n, a in enumerate(amounts, 1)]
    out = split_event(due, rows)
    missing = amount_missing(due, rows)
    if missing > 0:
        assert out is None
        return
    assert out is not None
    assert set(out) == {r.id for r in rows}
    for r in rows:
        x = out[r.id]
        assert x.principal + x.interest + x.fee == -r.amount
        assert min(x.principal, x.interest, x.fee) >= 0
    assert sum((x.principal for x in out.values()), D(0)) == due.principal
    assert sum((x.fee for x in out.values()), D(0)) == due.fee
    assert sum((x.interest for x in out.values()), D(0)) == -missing
    random.Random(seed).shuffle(rows)
    assert split_event(due, rows) == out


# ---------------------------------------------------------------- disbursements

BIG = terms(principal=D("100000.00"), signed_on=date(2025, 6, 1), first_payment_on=date(2025, 7, 1))


def found_for(due: list[LoanDue], rows: list[MovementRow], **kw: Any) -> EventLinkResult:
    return find_disbursement_links([(d, d.expected) for d in due], rows, **kw)


def test_every_loan_has_a_disbursement() -> None:
    """3.q: none entered, some of the principal, and all of it. They always add up to it."""
    first, second = disb(date(2025, 9, 10), "30000.00"), disb(date(2025, 8, 1), "70000.00")
    for events, expected in (
        ([], [(0, date(2025, 6, 1), D("100000.00"))]),
        ([first], [(0, date(2025, 6, 1), D("70000.00")), (9, date(2025, 9, 10), D("30000.00"))]),
        (
            [first, replace(second, id=11)],
            [(11, date(2025, 8, 1), D("70000.00")), (9, date(2025, 9, 10), D("30000.00"))],
        ),
    ):
        s = build(BIG, events=events)
        found = loan_disbursements(s, C)
        assert [(d.seq, d.due, d.principal) for d in found] == expected
        assert sum((d.principal for d in found), D(0)) == BIG.principal
        assert all(d.kind != "disbursement" for d in loan_dues(s, C, *FAR))


def test_example_of_the_disbursements() -> None:
    """3.p: 70 000 on 1 June and 30 000 on 10 September are proposed and are all principal; the
    salary of 1 500 on 13 September is not a candidate."""
    found = loan_disbursements(build(BIG, events=[disb(date(2025, 9, 10), "30000.00")]), C)
    rows = [
        entry(1, "2025-06-01", "70000.00"),
        entry(2, "2025-09-10", "30000.00"),
        entry(3, "2025-09-13", "1500.00"),
    ]
    result = found_for(found, rows)
    assert [(p.due.seq, p.movement_ids) for p in result.proposals] == [(0, (1,)), (9, (2,))]
    for due, row in zip(found, rows, strict=False):
        assert split_event(due, [row]) == {row.id: LoanSplit(row.amount, D(0), D(0))}


def test_conditions_of_an_entry() -> None:
    [due] = loan_disbursements(build(BIG), C)
    good = entry(1, "2025-06-08", "99999.99")
    assert len(found_for([due], [good]).proposals) == 1  # 7 days, 0,01
    for bad in (
        replace(good, trade_date=date(2025, 6, 9)),
        replace(good, amount=D("99999.98")),
        replace(good, currency="USD"),
        replace(good, account_id=2),
        replace(good, instrument_id=3),
        replace(good, type=MovementType.WITHDRAWAL, amount=-good.amount),
    ):
        assert found_for([due], [bad]) == EventLinkResult((), (), False)
    assert found_for([replace(due, account_id=None)], [good]).proposals == ()
    # the amount looked for is the caller's
    assert find_disbursement_links([(due, D("99000.00"))], [good]).proposals == ()
    less = entry(1, "2025-06-01", "99000.00")
    assert len(find_disbursement_links([(due, D("99000.00"))], [less]).proposals) == 1
    assert found_for([due], [good], dismissed={(due.key, 1)}).proposals == ()
    assert found_for([due], [good], linked_movements={1}).proposals == ()
    assert found_for([due], [good], linked_dues={due.key}).proposals == ()
    assert found_for([due], [good], pair_budget=0).truncated
    many = [entry(n, "2020-01-01", "1.00") for n in range(LOAN_LINK_SCAN_MAX + 1)]
    assert found_for([due], many).truncated


def test_never_proposed_alone_when_in_doubt() -> None:
    """3.s: two candidates, or one that serves two loans."""
    [due] = loan_disbursements(build(BIG), C)
    two = found_for([due], [entry(1, "2025-06-03", "100000.00"), entry(2, "2025-06-01", "100000")])
    assert two.proposals == ()
    assert [o.movement_ids for o in two.ambiguous[0].options] == [(2,), (1,)]
    [other] = loan_disbursements(build(replace(BIG, id=2)), C)
    shared = found_for([due, other], [entry(1, "2025-06-01", "100000.00")])
    assert shared.proposals == ()
    assert [a.due.loan_id for a in shared.ambiguous] == [1, 2]


def test_twenty_old_disbursements() -> None:
    """3.r: self-build mortgage of 2018, 20 disbursements of 4 000 or so every 40 days."""
    t = terms(
        principal=D("80000.00"), n_payments=240, signed_on=date(2018, 1, 1),
        first_payment_on=date(2018, 2, 1),
    )  # fmt: skip
    events = [
        replace(disb(date(2018, 1, 1) + timedelta(days=40 * n), f"{4000 + n}.00"), id=n)
        for n in range(1, 20)
    ]
    found = loan_disbursements(build_schedule(t, [], events, TODAY), C)
    assert len(found) == 20
    rows = [
        entry(100 + n, (d.due + timedelta(days=2)).isoformat(), str(d.expected))
        for n, d in enumerate(found)
    ]
    assert [p.movement_ids[0] for p in found_for(found, rows).proposals] == list(range(100, 120))
    windows = event_windows(found)
    assert len(windows) == 20
    assert windows[0] == (date(2017, 12, 25), date(2018, 1, 8))
    near = [replace(found[0], due=date(2018, 1, d)) for d in (31, 1, 16)]
    assert event_windows(near) == [(date(2017, 12, 25), date(2018, 2, 7))]


def test_chosen_by_hand() -> None:
    """Any account of the currency, also of a loan without a charge account, at most 60 days."""
    s = build(BIG, events=[disb(date(2025, 9, 10), "30000.00")])
    second = loan_disbursements(s, None)[1]
    row = entry(1, "2025-11-09", "10000.00", account_id=5)  # 60 days
    assert eligible_by_hand(second, row)
    for bad in (
        replace(row, trade_date=date(2025, 11, 10)),
        replace(row, currency="USD"),
        replace(row, instrument_id=3),
        mov(1, "2025-09-10", "-10000.00"),
    ):
        assert not eligible_by_hand(second, bad)
    # several entries: less is allowed and said, more than 0,01 over is not
    rest = entry(2, "2025-09-10", "20000.01")
    assert amount_missing(second, [row]) == D("20000.00")
    assert split_event(second, [row, rest]) == {
        1: LoanSplit(D("10000.00"), D(0), D(0)),
        2: LoanSplit(D("20000.01"), D(0), D(0)),
    }
    assert split_event(second, [row, replace(rest, amount=D("20000.02"))]) is None
    charge = only(loan_dues(build(terms(), events=[CANCEL]), None, *FAR))
    assert eligible_by_hand(charge, mov(1, "2025-05-15", "-60.00", account_id=5))
    assert not eligible_by_hand(charge, mov(1, "2025-05-16", "-60.00"))
    assert not eligible_by_hand(charge, entry(1, "2025-03-16", "60.00"))
