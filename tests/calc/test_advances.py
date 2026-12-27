"""Advances to justify (SPEC 16.3.10), criterion 3.l: every figure worked out by hand. Invented
data. `pending` is what is left of the money of others: above 0 the user holds it, below 0 it is
owed to them."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal as D

from hypothesis import given
from hypothesis import strategies as st

from app.core.calc import Calculator, MappingFxSeries
from app.core.calc.advances import (
    AdvanceItemRow,
    AdvanceShare,
    absorb,
    foreign_cash,
    in_base,
    own_part,
    pending,
    pending_by_currency,
)
from app.core.calc.cashflow import CashflowCalculator, cashflow_rows_from_ledger
from app.core.calc.model import CashflowRow, CategoryInfo, CountedRow
from app.core.calc.networth import holder_net_worth, net_worth
from app.core.types import MovementType, Scope, ScopeKind
from tests.calc.helpers import LedgerBuilder

HOME = Scope(ScopeKind.HOUSEHOLD)
MARCH = date(2025, 3, 1)
NO_FX = MappingFxSeries("EUR", {})
MATERIAL = 7  # an expense category
CATS = {MATERIAL: CategoryInfo(MATERIAL, None, "expense")}


def item(
    n: int,
    on: date,
    amount: str,
    *,
    typed: str = "0",
    closing: str = "0",
    account: int | None = 1,
    advance: int = 1,
    currency: str = "EUR",
) -> AdvanceItemRow:
    return AdvanceItemRow(n, advance, account, on, currency, D(amount), D(typed), D(closing))


def march(day: int) -> date:
    return date(2025, 3, day)


# The example of the specification: an account with 2,000; on the 3rd 1,000 of an entity come in,
# and 400 and 240 are spent on the 10th and the 20th.
EXAMPLE = [item(2, march(3), "1000"), item(3, march(10), "-400"), item(4, march(20), "-240")]


def book(*entries: tuple[int, str]) -> LedgerBuilder:
    ledger = LedgerBuilder()
    ledger.account(1)
    ledger.move(1, MovementType.CONTRIBUTION, "2025-02-01", "2000")
    for day, amount in entries:
        kind = MovementType.WITHDRAWAL if amount.startswith("-") else MovementType.CONTRIBUTION
        ledger.move(1, kind, march(day), amount)
    return ledger


def month(ledger: LedgerBuilder, items: list[AdvanceItemRow]) -> tuple[D, D, Mapping[object, D]]:
    rows = cashflow_rows_from_ledger(ledger.build(), {m.id: None for m in ledger.movements})
    shares = {x.movement_id: AdvanceShare(1, x.amount, x.own) for x in items}
    stats = CashflowCalculator(own_part(rows, shares), CATS, []).month(MARCH)
    return stats.income, stats.expense, stats.expense_by_category


def worth(ledger: LedgerBuilder, items: list[AdvanceItemRow], on: date) -> tuple[D, D, D]:
    """(account, pending, net worth) on a day, as the table of the specification."""
    account = Calculator(ledger.build()).value(HOME, on)
    left = pending(items, on)
    return account, left, net_worth(on, account, {}, {}, "EUR", NO_FX, left).net


def test_example_of_the_specification() -> None:
    ledger = book((3, "1000"), (10, "-400"), (20, "-240"))
    table = {2: (2000, 0), 3: (3000, 1000), 10: (2600, 600), 20: (2360, 360)}
    for day, (account, left) in table.items():
        assert worth(ledger, EXAMPLE, march(day)) == (D(account), D(left), D(2000)), day
    assert month(ledger, EXAMPLE)[:2] == (D(0), D(0))


def test_what_is_left_is_given_back() -> None:
    ledger = book((3, "1000"), (10, "-400"), (20, "-240"), (28, "-360"))
    items = [*EXAMPLE, item(5, march(28), "-360")]
    assert worth(ledger, items, march(28)) == (D(2000), D(0), D(2000))
    assert month(ledger, items)[:2] == (D(0), D(0))


def test_the_user_takes_on_what_was_overspent() -> None:
    """400 more are spent: 1,000 − 400 − 240 − 400 = −40. Taking them on makes 40 of the last
    charge the user's: account 1,960, pending 0, net worth 1,960 and an expense of 40."""
    ledger = book((3, "1000"), (10, "-400"), (20, "-240"), (28, "-400"))
    items = [*EXAMPLE, item(5, march(28), "-400")]
    assert worth(ledger, items, march(28)) == (D(1960), D(-40), D(2000))
    assert absorb(items, D(-40)) == {5: D(40)}
    closed = [*EXAMPLE, item(5, march(28), "-400", closing="40")]
    assert worth(ledger, closed, march(28)) == (D(1960), D(0), D(1960))
    income, expense, by_category = month(ledger, closed)
    assert (income, expense) == (D(0), D(40))
    assert by_category == {None: D(40)}


def test_the_user_keeps_what_was_left_over() -> None:
    """360 left, and the user keeps them: they are income of the 3rd of March, where the last
    (and only) entry is."""
    ledger = book((3, "1000"), (10, "-400"), (20, "-240"))
    assert absorb(EXAMPLE, D(360)) == {2: D(360)}
    closed = [item(2, march(3), "1000", closing="360"), *EXAMPLE[1:]]
    assert worth(ledger, closed, march(20)) == (D(2360), D(0), D(2360))
    assert month(ledger, closed)[:2] == (D(360), D(0))


def test_the_user_pays_first() -> None:
    """300 paid on the 5th for someone else and returned on the 25th: meanwhile they are owed."""
    ledger = book((5, "-300"), (25, "300"))
    items = [item(2, march(5), "-300"), item(3, march(25), "300")]
    assert worth(ledger, items, march(4)) == (D(2000), D(0), D(2000))
    assert worth(ledger, items, march(5)) == (D(1700), D(-300), D(2000))
    assert worth(ledger, items, march(24)) == (D(1700), D(-300), D(2000))
    assert worth(ledger, items, march(25)) == (D(2000), D(0), D(2000))
    assert month(ledger, items)[:2] == (D(0), D(0))


def test_a_refund_of_a_purchase_adds_to_what_is_pending() -> None:
    """1,000 in, 400 spent, 150 of them refunded: 1,000 − 400 + 150 = 750."""
    items = [*EXAMPLE[:2], item(9, march(15), "150")]
    assert pending(items, march(15)) == D(750)


def test_an_own_purchase_in_the_same_ticket() -> None:
    """A ticket of 400 with 25.50 of the user: only 374.50 were for the advance, so 1,000 −
    374.50 − 240 = 385.50 are left and the month has an expense of 25.50."""
    ledger = book((3, "1000"), (10, "-400"), (20, "-240"))
    items = [EXAMPLE[0], item(3, march(10), "-400", typed="25.50"), EXAMPLE[2]]
    assert worth(ledger, items, march(20)) == (D(2360), D("385.50"), D("1974.50"))
    assert month(ledger, items)[:2] == (D(0), D("25.50"))


def test_taking_it_on_goes_back_while_one_movement_is_not_enough() -> None:
    """100 in and 60, 50 and 80 out: −90. The last charge takes 80 and the one before, 10."""
    items = [
        item(1, march(1), "100"),
        item(2, march(2), "-60"),
        item(3, march(3), "-50"),
        item(4, march(4), "-80"),
    ]
    assert absorb(items, pending(items, march(31))) == {4: D(80), 3: D(10)}
    # 45 of the 50 were already the user's: −45, and the last charge is enough
    typed = [*items[:2], item(3, march(3), "-50", typed="45"), items[3]]
    assert pending(typed, march(31)) == D(-45)
    assert absorb(typed, D(-45)) == {4: D(45)}
    more = [item(1, march(1), "10"), *typed[1:]]  # −135: 80, the 5 left and 50 of the 60
    assert absorb(more, pending(more, march(31))) == {4: D(80), 3: D(5), 2: D(50)}
    # the same day: the one with the higher number is the most recent
    tie = [item(1, march(1), "-5"), item(2, march(1), "-5")]
    assert absorb(tie, D(-10)) == {2: D(5), 1: D(5)}


def test_two_accounts_and_two_holders() -> None:
    """1,000 come into the account of holder 11; 300 are spent from an account that is 60 % of 11
    and 40 % of 12. Left: 700. Of 11, 1,000 − 180 = 820; of 12, −120 (they are owed)."""
    items = [item(1, march(3), "1000", account=1), item(2, march(10), "-300", account=2)]
    shares = {1: {11: D(100)}, 2: {11: D(60), 12: D(40)}}
    on = march(31)
    assert pending_by_currency(items, on) == {"EUR": D(700)}
    assert pending_by_currency(items, on, 11, shares) == {"EUR": D(820)}
    assert pending_by_currency(items, on, 12, shares) == {"EUR": D(-120)}
    # With 500 in the first account and 500 in the second before: 1,500 and 200 now. Each holder
    # keeps what they had: 500 + 300 = 800 and 200.
    first = holder_net_worth(on, 11, D(1500) + D(120), {}, {}, {}, "EUR", NO_FX, D(820))
    second = holder_net_worth(on, 12, D(80), {}, {}, {}, "EUR", NO_FX, D(-120))
    assert (first, second) == (D(800), D(200))


def test_another_currency_at_the_rate_of_each_day() -> None:
    """500 USD come in with 1 EUR = 1.25 USD (400 EUR) and are still there when 1 EUR = 1.60 USD
    (312.50 EUR): the account and what is pending change alike, so the net worth does not."""
    ledger = LedgerBuilder()
    ledger.account(1, currency="USD")
    ledger.rate("USD", "2025-03-01", "1.25")
    ledger.rate("USD", "2025-03-20", "1.60")
    ledger.move(1, MovementType.CONTRIBUTION, march(3), "500", currency="USD")
    built = ledger.build()
    calc = Calculator(built)
    items = [item(1, march(3), "500", currency="USD")]
    for day, base in ((3, "400"), (19, "400"), (20, "312.5")):
        left, missing = in_base(pending_by_currency(items, march(day)), "EUR", built.fx, march(day))
        assert (left, missing) == (D(base), False)
        value = calc.value(HOME, march(day))
        assert net_worth(march(day), value, {}, {}, "EUR", built.fx, left).net == 0
    assert in_base({"USD": D(5), "EUR": D(1)}, "EUR", NO_FX, march(3)) == (D(1), True)


def test_money_of_others_in_the_liquid_accounts() -> None:
    liquid = {1}
    on = march(31)
    assert foreign_cash(EXAMPLE, on, liquid) == {"EUR": D(360)}
    # what is owed is not added, and one advance does not pay for another
    owed = [item(9, march(5), "-300", advance=2)]
    assert foreign_cash(owed, on, liquid) == {}
    assert foreign_cash([*EXAMPLE, *owed], on, liquid) == {"EUR": D(360)}
    # received in an account that is not liquid and partly spent from the liquid one
    outside = [item(1, march(1), "1000", account=2), item(2, march(2), "-400")]
    assert foreign_cash(outside, on, liquid) == {}
    # 200 arrived in the liquid one after paying 300 from the other: nothing is of others
    late = [item(1, march(1), "-300", account=2), item(2, march(2), "200")]
    assert foreign_cash(late, on, liquid) == {}
    # an account outside the net worth does not count
    assert foreign_cash([item(1, march(1), "10", account=None)], on, liquid) == {}
    assert pending_by_currency([item(1, march(1), "10", account=None)], on) == {}


def test_an_amount_corrected_below_its_own_part() -> None:
    """45 of 50 were the user's and the bank corrects the charge to 30: all of it is theirs."""
    found = item(1, march(1), "-30", typed="45")
    assert (found.own, found.foreign) == (D(-30), D(0))


def test_the_own_part_in_the_base_currency_is_proportional() -> None:
    """A charge of 90 USD that was 80.01 EUR, 30 USD of them the user's: 26.67 EUR."""
    row = CountedRow(
        movement_id=1, on=MARCH, account_id=1, currency="USD", amount=D(-90),
        amount_base=D("-80.01"), category_id=MATERIAL, side="expense", value=D("80.01"),
        cp_key=None, desc_key=None,
    )  # fmt: skip
    [found] = own_part([row], {1: AdvanceShare(1, D(-90), D(-30))})
    assert (found.amount, found.amount_base, found.value) == (D(-30), D("-26.67"), D("26.67"))
    assert own_part([row], {1: AdvanceShare(1, D(-90), D(-90))}) == [row]
    assert own_part([row], {1: AdvanceShare(1, D(-90), D(0))}) == []
    flow = CashflowRow(MARCH, 1, MovementType.WITHDRAWAL, D("-80.01"), MATERIAL, 1)
    assert own_part([flow], {1: AdvanceShare(1, D(-90), D(-30))})[0].amount_base == D("-26.67")


@given(
    st.lists(
        st.tuples(
            st.integers(1, 28),
            st.integers(-100_000, 100_000).filter(bool),
            st.integers(0, 100_000),
        ),
        max_size=12,
    )
)
def test_taking_it_on_always_leaves_nothing_pending(rows: list[tuple[int, int, int]]) -> None:
    items = [
        AdvanceItemRow(n, 1, 1, march(day), "EUR", D(cents) / 100, D(min(own, abs(cents))) / 100,
                       D(0))
        for n, (day, cents, own) in enumerate(rows)
    ]  # fmt: skip
    left = pending(items, march(31))
    parts = absorb(items, left)
    after = [
        AdvanceItemRow(x.movement_id, 1, 1, x.on, "EUR", x.amount, x.typed,
                       parts.get(x.movement_id, D(0)))
        for x in items
    ]  # fmt: skip
    assert all(v > 0 for v in parts.values())
    assert all(x.typed + x.closing <= abs(x.amount) for x in after)
    assert pending(after, march(31)) == 0
