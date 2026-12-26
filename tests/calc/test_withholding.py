"""What is withheld at source and how it helps to recognise the charge. Cases worked by hand,
invented figures."""

from __future__ import annotations

import time
from datetime import date
from decimal import Decimal as D

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.calc.interest import Entry, match_withholdings
from app.core.calc.withholding import (
    Bracket,
    Schedule,
    expected_tax,
    in_force,
    is_usual,
    single_rate,
)

FLAT = Schedule(date(2026, 1, 1), (Bracket(D(0), D(19)),))
# nothing up to 1000, then 30 %
FREE = Schedule(date(2026, 1, 1), (Bracket(D(0), D(0)), Bracket(D(1000), D(30))), "year")


@pytest.mark.parametrize(
    ("schedule", "amount", "prior", "tax"),
    [
        (FLAT, "100", "0", "19.00"),
        (FLAT, "0.05", "0", "0.01"),  # 0.0095, to the nearest cent
        (FLAT, "100", "5000", "19.00"),  # per payment: what came before does not count
        (FREE, "600", "0", "0.00"),
        (FREE, "600", "600", "60.00"),  # 200 above the free 1000, at 30 %
        (FREE, "600", "2000", "180.00"),
        (FREE, "-5", "0", "0.00"),
    ],
)
def test_expected_tax(schedule: Schedule, amount: str, prior: str, tax: str) -> None:
    assert expected_tax(schedule, D(amount), D(prior)) == D(tax)


def test_no_withholding_one_rate_and_the_date_in_force() -> None:
    none = Schedule(date(2027, 1, 1), (Bracket(D(0), D(19)),), withholds=False)
    assert expected_tax(none, D(100)) == D("0.00")
    assert (single_rate(FLAT), single_rate(FREE), single_rate(none)) == (D(19), None, D(0))
    assert in_force([none, FLAT], date(2025, 12, 31)) is None
    assert in_force([none, FLAT], date(2026, 12, 31)) is FLAT
    assert in_force([none, FLAT], date(2027, 1, 1)) is none


def test_the_tolerance_is_two_cents_or_half_a_point() -> None:
    assert is_usual(D("0.01"), D("0.02"), D("0.10"))
    assert is_usual(D("195"), D("190"), D("1000"))
    assert not is_usual(D("195.01"), D("190"), D("1000"))


def entry(i: int, day: int, amount: str, **kw: object) -> Entry:
    return Entry(i, 1, date(2026, 2, day), D(amount), **kw)  # type: ignore[arg-type]


def ids(found: dict[int, Entry]) -> dict[int, int]:
    return {i: c.id for i, c in found.items()}


def test_the_charge_that_agrees_wins_over_an_older_one() -> None:
    interest = entry(1, 1, "100", expected=D(19))
    other, right = entry(10, 2, "30"), entry(11, 5, "19")
    assert ids(match_withholdings([interest], [other, right])) == {1: 11}
    assert ids(match_withholdings([entry(1, 1, "100")], [other, right])) == {1: 10}


def test_a_later_interest_keeps_its_charge() -> None:
    first, second = entry(1, 1, "100", expected=D(19)), entry(2, 2, "200", expected=D(38))
    assert ids(match_withholdings([first, second], [entry(10, 3, "38")])) == {2: 10}


def test_a_charge_that_is_only_an_amount_needs_to_agree() -> None:
    plain = entry(10, 2, "25", strong_only=True)
    assert match_withholdings([entry(1, 1, "100", expected=D(19))], [plain]) == {}
    assert match_withholdings([entry(1, 1, "100")], [plain]) == {}
    agrees = entry(11, 2, "19", strong_only=True)
    assert ids(match_withholdings([entry(1, 1, "100", expected=D(19))], [agrees])) == {1: 11}


def test_the_choices_of_the_user_are_never_changed() -> None:
    a, b = entry(1, 1, "100", expected=D(19)), entry(2, 1, "100", expected=D(19))
    right, other = entry(10, 2, "19"), entry(11, 2, "12")
    # no charge for the first one: the second takes the right one
    assert ids(match_withholdings([a, b], [right], {1: None}, frozenset())) == {2: 10}
    # the first one took an odd charge by hand: it is not given to anyone else
    found = match_withholdings([a, b], [right, other], {1: other}, frozenset({11}))
    assert ids(found) == {1: 11, 2: 10}
    # a charge chosen for an interest of another year stays taken
    assert match_withholdings([a], [right], {}, frozenset({10})) == {}


amounts = st.decimals("0.01", "100000", places=2)


@settings(max_examples=60, deadline=None)
@given(amounts, st.lists(amounts, max_size=6), st.decimals("0", "100", places=2))
def test_a_charge_answers_once_and_is_at_most_half(base: D, others: list[D], rate: D) -> None:
    interests = [Entry(i, 1, date(2026, 2, 1), base, base * rate / 100) for i in (1, 2, 3)]
    charges = [Entry(100 + i, 1, date(2026, 2, 3), x) for i, x in enumerate(others)]
    found = match_withholdings(interests, charges)
    assert len({c.id for c in found.values()}) == len(found)
    assert all(c.amount <= base / 2 for c in found.values())


def slow_match(
    interests: list[Entry],
    charges: list[Entry],
    decided: dict[int, Entry | None],
    taken: frozenset[int],
) -> dict[int, Entry]:
    """The rule written plainly, looking at every charge for every interest."""
    used = taken | {c.id for c in decided.values() if c is not None}
    free = sorted((c for c in charges if c.id not in used), key=lambda c: (c.on, c.id))
    found = {i: c for i, c in decided.items() if c is not None}
    for strong in (True, False):
        for i in sorted(interests, key=lambda e: (e.on, e.id)):
            if i.id in found or i.id in decided or (strong and not i.expected):
                continue
            fits = [
                c
                for c in free
                if c.account_id == i.account_id
                and 0 <= (c.on - i.on).days <= 7
                and 0 < c.amount <= i.amount / 2
                and (
                    is_usual(c.amount, i.expected or D(0), i.amount)
                    if strong
                    else not c.strong_only
                )
            ]
            if strong:
                fits.sort(key=lambda c: (abs(c.amount - (i.expected or D(0))), c.on, c.id))
            if fits:
                found[i.id] = fits[0]
                free.remove(fits[0])
    return found


def some_entries(first_id: int, top: int, *, charge: bool) -> st.SearchStrategy[list[Entry]]:
    # few different amounts and days, so that ties and disputed charges are common
    one = st.tuples(
        st.integers(1, 2),
        st.integers(1, 20),
        st.integers(-1, top),
        st.none() | st.integers(0, top // 2),
        st.booleans(),
    )
    return st.lists(one, max_size=14).map(
        lambda rows: [
            Entry(
                first_id + n,
                account,
                date(2026, 2, day),
                D(cents) / 100,
                expected=None if charge or usual is None else D(usual) / 100,
                strong_only=charge and flag,
            )
            for n, (account, day, cents, usual, flag) in enumerate(rows)
        ]
    )


@settings(max_examples=400, deadline=None)
@given(
    some_entries(1, 24, charge=False),
    some_entries(100, 12, charge=True),
    st.dictionaries(st.integers(1, 14), st.none() | st.integers(0, 13), max_size=3),
    st.frozensets(st.integers(100, 113), max_size=3),
)
def test_the_match_is_the_one_of_the_plain_rule(
    interests: list[Entry],
    charges: list[Entry],
    choices: dict[int, int | None],
    taken: frozenset[int],
) -> None:
    decided = {
        i: None if c is None or c >= len(charges) else charges[c] for i, c in choices.items()
    }
    plain = slow_match(interests, charges, decided, taken)
    assert match_withholdings(interests, charges, decided, taken) == plain


@pytest.mark.parametrize("amount", ["19", "60"])  # the usual one, or too large for any interest
def test_thousands_of_interests_in_a_day_do_not_take_their_square(amount: str) -> None:
    many = 20_000
    interests = [entry(i, 1, "100", expected=D(19)) for i in range(many)]
    charges = [entry(many + i, 1, amount) for i in range(many)]
    start = time.perf_counter()
    found = match_withholdings(interests, charges)
    # about 1 s; comparing every pair would take minutes
    assert time.perf_counter() - start < 15
    assert len(found) == (many if amount == "19" else 0)
