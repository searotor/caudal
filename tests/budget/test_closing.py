"""The closing of a month over the invented households of `demo/` (SPEC 16.3.4).
`python -m tests.budget.closing` prints the tables, with 300 of them."""

from __future__ import annotations

from tests.budget.closing import CHOSEN, LINEAR, RATE, SHARE, early, measure
from tests.budget.methods import households


def test_the_closing_beats_projecting_what_has_been_spent() -> None:
    """In the first half of the month a rent on the 1st is not spending fast, and a few purchases
    say little of the rest: what is usual says more. Nor does it warn for nothing as often."""
    found = measure(households().sample(25, 42))
    assert found.months == 45  # the 15 with 8 months or more, three each
    assert found.within > 10
    for simple in (LINEAR, RATE):
        for day in (5, 10, 15):
            assert found.error(CHOSEN, day) < found.error(simple, day)
    assert found.false_warnings(CHOSEN) < found.false_warnings(LINEAR)


def test_the_curve_is_worth_it_when_the_purchases_have_a_shape() -> None:
    """Half of them in the first ten days: spreading the usual evenly expects them again."""
    found = measure([early(h) for h in households().sample(25, 42)])
    for day in (5, 10, 15, 25):
        assert found.error(CHOSEN, day) < found.error(SHARE, day)
    assert found.false_warnings(CHOSEN) < found.false_warnings(SHARE)
