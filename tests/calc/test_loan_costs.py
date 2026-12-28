"""The fees and expenses of a loan (SPEC 16.3.13): what is taken out of a disbursement, as an
expense inside an entry, and what the loan costs. Criteria 3.af, 3.ah and 3.aj, the pure parts.
Everything invented; the figures are worked out by hand in each test."""

from __future__ import annotations

from dataclasses import replace
from datetime import date
from decimal import Decimal as D

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.calc.cashflow import (
    CashflowCalculator,
    CashflowError,
    apply_loan_splits,
    apply_loan_splits_counted,
    cashflow_rows_from_ledger,
)
from app.core.calc.loan_links import (
    LOAN_LINK_SCAN_MAX,
    LoanDue,
    LoanSplit,
    eligible_by_hand,
    find_cost_links,
    find_disbursement_links,
    loan_disbursements,
    split_event,
)
from app.core.calc.model import CountedRow, MovementRow
from app.core.types import MovementType
from app.wealth.loan_costs import loan_cost
from tests.calc.helpers import LedgerBuilder
from tests.calc.test_loan_event_links import BIG, CANCEL, entry
from tests.calc.test_loan_flows import BANK_FEES, CATS, LOAN_INTEREST
from tests.calc.test_loan_links import PROPERTY, C, mov
from tests.calc.test_loan_prepayments import disb
from tests.calc.test_loans import build, terms

ZERO = D("0.00")
OPENING = ((1, "disbursement", 0), [(5, D("1000.00"))])


def initial(withheld: str = "0.00") -> LoanDue:
    """100 000 on 1 June, of which the bank kept `withheld`."""
    [due] = loan_disbursements(build(BIG), C, {0: D(withheld)})
    return due


# ------------------------------------------------------------------ what is taken out


def test_the_disbursement_of_the_example() -> None:
    """3.af. 100 000 owed, 1 000 kept, 99 000 in the account: the entry is 100 000 of principal
    less 1 000 of fee. What is looked for is D - W = 99 000."""
    due = initial("1000.00")
    assert (due.expected, due.principal, due.fee) == (99000, 100000, 1000)
    row = entry(1, "2025-06-01", "99000.00")
    assert split_event(due, [row]) == {1: LoanSplit(D("100000.00"), ZERO, D("1000.00"))}
    [found] = find_disbursement_links([(due, due.expected)], [row]).proposals
    assert (found.movement_ids, found.opening_fee) == ((1,), None)


@pytest.mark.parametrize(
    ("withheld", "arrived", "counted"),
    [
        ("400.00", "99000.00", "400.00"),  # W < D - A: 600 are left to explain
        ("1000.00", "99000.00", "1000.00"),  # W = D - A
        ("1500.00", "99000.00", "1000.00"),  # W > D - A: only what is missing
        ("1000.00", "100000.00", "0.00"),  # nothing is missing
        ("1000.00", "100000.01", "0.00"),  # one cent over, that is accepted
        ("0.00", "99000.00", "0.00"),  # nothing written: nothing counts
        ("100001.00", "50000.00", "50000.00"),  # more than the whole disbursement
    ],
)
def test_never_more_than_what_is_missing(withheld: str, arrived: str, counted: str) -> None:
    """3.ah: min(W, D - A)."""
    out = split_event(initial(withheld), [entry(1, "2025-06-01", arrived)])
    assert out == {1: LoanSplit(D(arrived) + D(counted), ZERO, D(counted))}


def test_with_several_entries_it_goes_to_the_largest() -> None:
    """3.ah: 60 000 and 39 000 of 100 000, with 1 000 kept. The first is 61 000 - 1 000."""
    rows = [entry(1, "2025-06-01", "39000.00"), entry(2, "2025-06-03", "60000.00")]
    assert split_event(initial("1000.00"), rows) == {
        1: LoanSplit(D("39000.00"), ZERO, ZERO),
        2: LoanSplit(D("61000.00"), ZERO, D("1000.00")),
    }
    same = [entry(4, "2025-06-01", "49500.00"), entry(3, "2025-06-03", "49500.00")]
    out = split_event(initial("1000.00"), same)
    assert out is not None
    assert (out[3].fee, out[4].fee) == (1000, 0)


CENTS = st.integers(1, 6_000_000).map(lambda n: D(n) / 100)


@PROPERTY
@given(amounts=st.lists(CENTS, min_size=1, max_size=10), withheld=st.integers(0, 12_000_000))
def test_the_parts_of_any_entries(amounts: list[D], withheld: int) -> None:
    rows = [entry(n, "2025-06-01", str(a)) for n, a in enumerate(amounts, 1)]
    kept, missing = D(withheld) / 100, D("100000.00") - sum(amounts, D(0))
    out = split_event(initial(str(kept)), rows)
    assert (out is None) == (missing < D("-0.01"))
    if out is None:
        return
    assert all(out[r.id].principal - out[r.id].fee == r.amount for r in rows)
    assert sum((x.fee for x in out.values()), D(0)) == max(min(kept, missing), D(0))
    assert all(x.interest == 0 and x.fee >= 0 for x in out.values())


# ------------------------------------------------------------------ income and expenses


@pytest.mark.parametrize(
    ("base", "fee", "principal"),
    [
        ("99000.0000", "1000.0000", "100000.0000"),  # in the base currency
        ("89100.0000", "900.0000", "90000.0000"),  # at 0,90
        # 99 000 x 0,923456 = 91 422,144; x 1 000 / 99 000 = 923,456
        ("91422.1440", "923.4560", "92345.6000"),
        # 0,33 / 99 = 0,00333... for each unit: 1 000 of them are 3 333,3333, and the rest closes
        ("330000.0000", "3333.3333", "333333.3333"),
    ],
)
def test_an_expense_inside_an_entry(base: str, fee: str, principal: str) -> None:
    """3.af in any currency: fee = q4(b x f / a) and principal = b + fee, so both add up to b."""
    book = LedgerBuilder()
    book.account(1)
    mid = book.move(1, MovementType.CONTRIBUTION, "2025-06-01", "99000.00")
    [row] = cashflow_rows_from_ledger(book.build(), {})
    row = replace(row, amount_base=D(base))
    split = {mid: LoanSplit(D("100000.00"), ZERO, D("1000.00"))}
    parts = apply_loan_splits([row], split, {mid: D("99000.00")}, LOAN_INTEREST, BANK_FEES)
    assert [(r.part, r.amount_base, r.category_id) for r in parts] == [
        ("fee", -D(fee), BANK_FEES), ("principal", D(principal), None),
    ]  # fmt: skip
    assert sum((r.amount_base for r in parts), D(0)) == D(base)
    month = CashflowCalculator(parts, CATS, [], base_currency="EUR").month(date(2025, 6, 1))
    assert (month.income, month.expense) == (0, D(fee))
    assert month.expense_by_category == {BANK_FEES: D(fee)}
    # all of what is owed is «other» in the bridge: the entry less the savings
    assert month.s_flows == -D(fee)

    counted = CountedRow(
        mid, row.on, 1, "EUR", D("99000.00"), D(base), None, "income", D(base), None, None
    )
    [only] = apply_loan_splits_counted([counted], split, LOAN_INTEREST, BANK_FEES)
    assert (only.part, only.side, only.category_id) == ("fee", "expense", BANK_FEES)
    assert (only.amount, only.amount_base, only.value) == (-1000, -D(fee), D(fee))


def test_a_split_that_adds_up_in_no_way_is_refused() -> None:
    book = LedgerBuilder()
    book.account(1)
    mid = book.move(1, MovementType.CONTRIBUTION, "2025-06-01", "99000.00")
    rows = cashflow_rows_from_ledger(book.build(), {})
    for wrong in (("99500.00", "0.00", "1000.00"), ("100000.00", "1.00", "1000.00")):
        split = {mid: LoanSplit(*(D(x) for x in wrong))}
        with pytest.raises(CashflowError, match="E_LOAN_SPLIT"):
            apply_loan_splits(rows, split, {mid: D("99000.00")}, LOAN_INTEREST, BANK_FEES)


# ------------------------------------------------------------------ proposals


def test_an_entry_without_the_opening_fee() -> None:
    """Only when nothing is D - W, and it says which fee."""
    due = initial()
    fees = dict([OPENING])
    less = entry(1, "2025-06-01", "99000.00")

    def found(*rows: MovementRow, d: LoanDue = due) -> list[tuple[tuple[int, ...], int | None]]:
        result = find_disbursement_links([(d, d.expected)], list(rows), opening_fees=fees)
        assert not result.ambiguous
        return [(p.movement_ids, p.opening_fee) for p in result.proposals]

    assert found(less) == [((1,), 5)]
    assert found(less, entry(2, "2025-06-02", "100000.00")) == [((2,), None)]
    # with 500 already taken out, what is looked for is 99 500 and then 98 500
    assert found(less, d=initial("500.00")) == []
    assert found(entry(3, "2025-06-02", "98500.00"), d=initial("500.00")) == [((3,), 5)]
    # two of them, or one that may be of another loan: the user chooses
    twice = [less, entry(2, "2025-06-02", "99000.00")]
    [doubt] = find_disbursement_links([(due, due.expected)], twice, opening_fees=fees).ambiguous
    assert [(o.movement_ids, o.opening_fee) for o in doubt.options] == [((1,), 5), ((2,), 5)]
    other = replace(due, loan_id=2, expected=D("99000.00"))
    result = find_disbursement_links(
        [(due, due.expected), (other, other.expected)], [less], opening_fees=fees
    )
    assert not result.proposals
    assert len(result.ambiguous) == 2


def cost(seq: int, on: str, amount: str, loan: int = 1) -> LoanDue:
    value = D(amount)
    return LoanDue(loan, "cost", seq, date.fromisoformat(on), value, value, ZERO, C, "EUR")


def test_the_charge_of_an_expense() -> None:
    """One charge of the account, 7 days away at most, of the same amount and of no other one."""
    appraisal = cost(1, "2025-05-15", "300.00")
    good = mov(1, "2025-05-22", "-299.99")
    assert [p.movement_ids for p in find_cost_links([appraisal], [good]).proposals] == [(1,)]
    for bad in (
        replace(good, trade_date=date(2025, 5, 23)),
        replace(good, amount=D("-299.98")),
        replace(good, currency="USD"),
        replace(good, account_id=2),
        replace(good, instrument_id=3),
        entry(1, "2025-05-22", "300.00"),  # a refund is only chosen by hand
    ):
        result = find_cost_links([appraisal], [bad])
        assert not result.proposals
        assert not result.ambiguous
    assert not find_cost_links([appraisal], [good], linked_movements={1}).proposals
    # two charges, or one for two expenses
    two = find_cost_links([appraisal], [good, mov(2, "2025-05-15", "-300.00")])
    assert not two.proposals
    assert len(two.ambiguous[0].options) == 2
    shared = find_cost_links([appraisal, cost(2, "2025-05-20", "300.00", loan=2)], [good])
    assert not shared.proposals
    assert len(shared.ambiguous) == 2
    assert find_cost_links([appraisal], [good], pair_budget=0).truncated
    many = [mov(n, "2020-01-01", "-1.00") for n in range(LOAN_LINK_SCAN_MAX + 1)]
    assert find_cost_links([appraisal], many).truncated


def test_what_can_be_chosen_by_hand() -> None:
    due = cost(1, "2025-05-15", "300.00")
    for row in (mov(1, "2025-07-14", "-1.00"), entry(1, "2025-03-16", "9000.00")):
        assert eligible_by_hand(due, row)
        assert eligible_by_hand(due, replace(row, account_id=2))
        assert not eligible_by_hand(due, replace(row, currency="USD"))
        assert not eligible_by_hand(due, replace(row, instrument_id=2))
        assert not eligible_by_hand(due, replace(row, amount=D(0)))
        assert not eligible_by_hand(due, replace(row, type=MovementType.TRANSFER_OUT))
    assert not eligible_by_hand(due, mov(1, "2025-07-15", "-1.00"))


# ------------------------------------------------------------------ what the loan costs


def test_the_cost_of_a_loan() -> None:
    """3.aj. Loan B of 5.13.5 cancelled on 16 March with a fee of 60. Interest: 100,00 on 1
    February (10 000 x 1 %), 83,75 on 1 March (8 374,52 x 1 %) and 33,66 on 16 March = 217,41.
    An appraisal of 300 before the signing and 150 for the registry on 20 March.

    On 10 February: 100 + 300 = 400 until today; 117,41 + 60 + 150 = 327,41 expected."""
    schedule = build(terms(), events=[CANCEL])
    expenses = [(date(2024, 12, 20), D("300.00")), (date(2025, 3, 20), D("150.00"))]
    found = loan_cost(schedule, expenses, date(2025, 2, 10))
    assert {k: (x.until_today, x.expected) for k, x in found.items()} == {
        "interest": (D("100.00"), D("117.41")),
        "prepayment_fees": (D(0), D("60.00")),
        "expenses": (D("300.00"), D("150.00")),
        "total": (D("400.00"), D("327.41")),
    }
    later = loan_cost(schedule, expenses, date(2026, 1, 1))["total"]
    assert (later.until_today, later.expected) == (D("727.41"), 0)


def test_later_disbursements_keep_what_was_taken_out_of_each() -> None:
    events = [disb(date(2025, 9, 10), "30000.00")]
    found = loan_disbursements(build(BIG, events=events), C, {9: D("250.00")})
    assert [(d.seq, d.expected, d.fee) for d in found] == [
        (0, D("70000.00"), ZERO), (9, D("29750.00"), D("250.00")),
    ]  # fmt: skip
