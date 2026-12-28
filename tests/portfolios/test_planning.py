"""Buying, rebalancing and selling with the data of the user (SPEC 16.4.4 to 16.4.6). The cases
are worked out by hand; everything is invented."""

from __future__ import annotations

from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select, text

from app.core.calc import Calculator
from app.core.calc.allocation import FeeRule, Switch
from app.core.calc.sale import LossUse
from app.core.types import MovementType, Scope, ScopeKind
from app.db import models as m
from app.portfolios import planning
from app.portfolios.planning import PriceUsed, Repurchase, SaleLine, SaleReport
from app.portfolios.service import PortfolioError, PortfolioInput, TargetInput
from app.portfolios.types import Missing, ReportScope
from tests.portfolios.planning_book import ADMIN, GUEST, PRICED, TODAY, VIEWER, Book, day

D = Decimal
ALL = ReportScope("all")


@pytest.fixture
def book(tmp_path: Path) -> Book:
    return Book(tmp_path)


def line(report: SaleReport, instrument: int, account: int | None = None) -> SaleLine:
    (found,) = [
        x for x in report.lines if x.instrument_id == instrument and account in (None, x.account_id)
    ]
    return found


def four(book: Book, values: tuple[str, str, str, str]) -> tuple[int, list[int], int]:
    """The portfolio of the examples: funds A, B and D at 10 and an ETF C at 62.50, all bought
    at half of their price, with targets 50, 20, 20 and 10."""
    account = book.account("Broker")
    a, b, d = (book.instrument(price="10") for _ in range(3))
    c = book.instrument("etf", "62.50")
    for i, price, value in zip((a, b, c, d), ("10", "10", "62.5", "10"), values, strict=True):
        units = D(value) / D(price)
        book.buy(account, i, str(units), str(D(value) / 2), "2024-01-10")
    pid = book.portfolios.create_from_account(ADMIN, account, "Mine")
    book.portfolios.set_targets(
        ADMIN,
        pid,
        [TargetInput(i, D(t)) for i, t in zip((a, b, c, d), (50, 20, 20, 10), strict=True)],
    )
    return pid, [a, b, c, d], account


def test_buy_example_of_the_specification(book: Book) -> None:
    pid, (a, b, c, d), account = four(book, ("5200", "2300", "1500", "1000"))
    book.portfolios.set_broker_fee(ADMIN, account, FeeRule(D(3)))
    report = book.planning.buy(VIEWER, pid, D(2000))
    assert report.plan is not None
    assert {x.instrument_id: (x.amount, x.fee, x.units) for x in report.plan.lines} == {
        a: (D("813.75"), 0, None),
        b: (D("105.50"), 0, None),
        c: (875, 3, 14),
        d: (D("202.75"), 0, None),
    }
    assert {x.account_id for x in report.plan.lines} == {account}
    assert report.prices[c] == PriceUsed(PRICED, None, False)
    assert (report.sold_with_loss, report.no_fee, report.missing) == ([], [], ())


def test_buy_in_another_currency(book: Book) -> None:
    """An ETF at 100 USD with 1.25 USD per EUR costs 80; the fee of 5 USD of the account, 4.
    500 - 4 = 496: 6 units, 480, and 16 are left. The rate is of the 9th and the price of the
    1st, more than five working days before."""
    account = book.account("Dollars", currency="USD")
    etf = book.instrument("etf", currency="USD")
    book.price(etf, "100", day("2026-06-01"), "USD")
    book.rate("USD", "1.25", "2026-06-09")
    pid = book.portfolios.create(ADMIN, PortfolioInput("Mine"))
    book.portfolios.set_targets(ADMIN, pid, [TargetInput(etf, D(100), buy_account_id=account)])
    book.portfolios.set_broker_fee(ADMIN, account, FeeRule(D(5)))
    report = book.planning.buy(VIEWER, pid, D(500))
    assert report.plan is not None
    (order,) = report.plan.lines
    assert (order.account_id, order.units, order.amount, order.fee) == (account, 6, 480, 4)
    assert report.plan.cash_left == 16
    assert report.prices == {etf: PriceUsed(day("2026-06-01"), day("2026-06-09"), True)}


def test_no_plan_while_something_is_missing(book: Book) -> None:
    account = book.account("Broker")
    fund, unpriced, late = (
        book.instrument(price="10"),
        book.instrument(),
        book.instrument(price="1"),
    )
    foreign = book.instrument("etf", "5", currency="CHF")
    book.buy(account, fund, "10", "100", "2025-01-10")
    book.buy(account, unpriced, "10", "100", "2025-01-10")
    pid = book.portfolios.create_from_account(ADMIN, account, "Mine")
    report = book.planning.buy(VIEWER, pid, D(100))
    assert (report.plan, report.missing) == (None, [Missing("targets")])

    book.portfolios.set_targets(
        ADMIN,
        pid,
        [
            TargetInput(fund, D(40)),
            TargetInput(unpriced, D(40)),
            TargetInput(foreign, D(20), buy_account_id=account),
        ],
    )
    book.buy(account, late, "10", "10", "2025-01-10")
    book.portfolios.set_positions(
        ADMIN, pid, [(account, fund), (account, unpriced), (account, late)]
    )
    expected = [
        Missing("price", unpriced, on=TODAY),
        Missing("targets", late),
        Missing("fx", foreign, on=TODAY),
    ]
    for found in (
        book.planning.buy(VIEWER, pid, D(100)),
        book.planning.rebalance(VIEWER, pid, with_sales=True),
    ):
        assert found.plan is None
        assert sorted(found.missing, key=lambda x: x.instrument_id or 0) == expected


def test_position_that_sold_more_than_it_had(book: Book) -> None:
    account = book.account("Broker")
    fund = book.instrument(price="10")
    book.buy(account, fund, "10", "100", "2025-01-10")
    book.sell(account, fund, "11", "120", "2025-02-10")
    pid = book.portfolios.create_from_account(ADMIN, account, "Mine")
    book.portfolios.set_targets(ADMIN, pid, [TargetInput(fund, D(100))])
    broken = Missing("negative_units", fund, account, TODAY)
    report = book.planning.buy(VIEWER, pid, D(100))
    assert (report.plan, report.missing) == (None, [broken])
    sale = book.planning.sale(VIEWER, ALL, D(10))
    assert (sale.lines, sale.missing) == ([], [broken])


def test_amounts_that_are_not_money(book: Book) -> None:
    pid, _, _ = four(book, ("5200", "2300", "1500", "1000"))
    for bad in ("0", "-5", "1.001", "NaN", "Infinity", "100000000000"):
        with pytest.raises(PortfolioError, match="E_PORTFOLIO_VALUE"):
            book.planning.buy(VIEWER, pid, D(bad))
        with pytest.raises(PortfolioError, match="E_PORTFOLIO_VALUE"):
            book.planning.sale(VIEWER, ALL, D(bad))
    for scope in (ReportScope("portfolio", 999), ReportScope("portfolio")):
        with pytest.raises(PortfolioError, match="E_NOT_FOUND"):
            book.planning.sale(VIEWER, scope, D(1))
    with pytest.raises(PortfolioError, match="E_NOT_FOUND"):
        book.planning.buy(VIEWER, 999, D(1))


def test_guest_sees_nothing(book: Book) -> None:
    for call in (
        lambda: book.planning.buy(GUEST, 1, D(1)),
        lambda: book.planning.rebalance(GUEST, 1),
        lambda: book.planning.sale(GUEST, ALL, D(1)),
    ):
        with pytest.raises(PermissionError):
            call()


# --------------------------------------------------------------------------- rebalancing


def test_rebalance_example_of_the_specification(book: Book) -> None:
    pid, (a, b, _, d), account = four(book, ("7000", "1000", "1500", "500"))
    report = book.planning.rebalance(VIEWER, pid)
    assert report.plan is not None
    assert report.plan.switches == [
        Switch(a, account, b, account, D(1125)),
        Switch(a, account, d, account, D("562.50")),
    ]
    assert (report.taxed_switches, report.sales) == (False, [])


def test_another_country_has_no_switches_without_tax(book: Book) -> None:
    """A is 2,000 over its target; there, taking it down is a sale. It cost half: 1,000 of gain,
    and with 20 % typed, 200. The user can say that one of them can be switched."""
    book.settings(default_country="PT", tax_estimate_pct="20")
    pid, (a, b, c, d), account = four(book, ("7000", "1000", "1500", "500"))
    report = book.planning.rebalance(VIEWER, pid, with_sales=True)
    assert report.plan is not None
    assert (report.taxed_switches, report.plan.switches) == (True, [])
    (option,) = report.sales
    assert (option.instrument_id, option.amount, option.outcome.gain) == (a, 2000, 1000)
    assert (option.tax, option.proposed, option.pct_after) == (200, False, 50)

    book.portfolios.set_targets(
        ADMIN,
        pid,
        [
            TargetInput(a, D(50), tax_free_switch=True),
            TargetInput(b, D(20), tax_free_switch=True),
            TargetInput(c, D(20)),
            TargetInput(d, D(10)),
        ],
    )
    again = book.planning.rebalance(VIEWER, pid)
    assert again.plan is not None
    # A and B share 8,000 at 50 and 20: 5,714.28 and 2,285.71
    assert again.plan.switches == [Switch(a, account, b, account, D("1285.71"))]


def etf_over(book: Book) -> tuple[int, int, int, int]:
    """10,000: an ETF at 100 with 40 units, 4,000, and a target of 20 %; another at 50, with
    2,000 and 40 %; a fund with 4,000 and 40 %. Over by 2,000: 20 units, bought at 90."""
    account = book.account("Broker")
    over, under = book.instrument("etf", "100"), book.instrument("etf", "50")
    fund = book.instrument(price="10")
    book.buy(account, over, "40", "3600", "2024-01-10")
    book.buy(account, under, "40", "2000", "2024-01-10")
    book.buy(account, fund, "400", "4000", "2024-01-10")
    pid = book.portfolios.create_from_account(ADMIN, account, "Mine")
    book.portfolios.set_targets(
        ADMIN, pid, [TargetInput(over, D(20)), TargetInput(under, D(40)), TargetInput(fund, D(40))]
    )
    book.portfolios.set_broker_fee(ADMIN, account, FeeRule(D(5)))
    return pid, account, over, under


def test_selling_an_etf_only_when_asked(book: Book) -> None:
    """2,000 - 5 of fee - 1,800 of cost = 195 of gain; at 20 %, 39 of tax. What is received,
    1,995, buys the other ETF, with another fee of 5: 49 in all."""
    pid, account, over, _ = etf_over(book)
    book.settings(tax_estimate_pct="20")
    assert book.planning.rebalance(VIEWER, pid).sales == []
    report = book.planning.rebalance(VIEWER, pid, with_sales=True)
    assert report.plan is not None
    assert (report.plan.listed_over, report.plan.switches) == ([over], [])
    (x,) = report.sales
    assert (x.account_id, x.instrument_id, x.amount) == (account, over, 2000)
    assert (x.outcome.units, x.outcome.proceeds, x.outcome.gain) == (20, 1995, 195)
    assert (x.tax, x.sale_fee, x.next_buy_fee, x.cost) == (39, 5, 5, 49)
    assert (x.pct_after, x.proposed) == (20, False)  # nothing is accepted from the start

    settings, _ = book.portfolios.plan_inputs(VIEWER, pid)
    for most, proposed in (("48.99", False), ("49", True)):
        book.portfolios.update(ADMIN, pid, replace(settings, max_sale_cost=D(most)))
        (x,) = book.planning.rebalance(VIEWER, pid, with_sales=True).sales
        assert x.proposed is proposed


def test_only_the_furthest_are_worked_out(book: Book, monkeypatch: pytest.MonkeyPatch) -> None:
    """Over the most that is worked out it is said how many are left; and asking twice works it
    out once, until something is written."""
    monkeypatch.setattr(planning, "MAX_SALES", 1)
    account = book.account("Broker")
    far, near, fund = (
        book.instrument("etf", "10"),
        book.instrument("etf", "10"),
        book.instrument(price="10"),
    )
    for instrument, units in ((near, "300"), (far, "500"), (fund, "200")):
        book.buy(account, instrument, units, "100", "2024-01-10")
    pid = book.portfolios.create_from_account(ADMIN, account, "Mine")
    targets = [TargetInput(far, D(10)), TargetInput(near, D(10)), TargetInput(fund, D(80))]
    book.portfolios.set_targets(ADMIN, pid, targets)
    report = book.planning.rebalance(VIEWER, pid, with_sales=True)
    assert ([x.instrument_id for x in report.sales], report.sales_left_out) == ([far], 1)
    assert book.planning.rebalance(VIEWER, pid, with_sales=True) is report
    book.price(far, "11", TODAY)
    assert book.planning.rebalance(VIEWER, pid, with_sales=True) is not report


def test_without_a_percentage_there_is_no_tax(book: Book) -> None:
    """Criterion 4.g: with a gain the cost is not known and it is not proposed; with a loss
    there is nothing to pay, so the cost is the fees."""
    pid, _, over, _ = etf_over(book)
    settings, _ = book.portfolios.plan_inputs(VIEWER, pid)
    book.portfolios.update(ADMIN, pid, replace(settings, max_sale_cost=D(1000)))
    (x,) = book.planning.rebalance(VIEWER, pid, with_sales=True).sales
    assert (x.tax, x.cost, x.proposed) == (None, None, False)
    assert line(book.planning.sale(VIEWER, ALL, D(100)), over).tax is None

    book.price(over, "80", TODAY)  # 3,200 of 9,200: 1,840 is 20 %; 1,360 over, 17 units
    (x,) = book.planning.rebalance(VIEWER, pid, with_sales=True).sales
    assert (x.outcome.units, x.outcome.gain) == (17, 1360 - 5 - 1530)
    assert (x.tax, x.cost, x.proposed) == (None, 10, True)


def test_switch_only_between_the_same_holders(book: Book) -> None:
    both = book.account("Both", {book.one: "50", book.two: "50"})
    alone = book.account("Alone")
    a, b = book.instrument(price="10"), book.instrument(price="10")
    book.buy(both, a, "90", "900", "2024-01-10")
    book.buy(alone, b, "10", "100", "2024-01-10")
    pid = book.portfolios.create(ADMIN, PortfolioInput("Mine"))
    book.portfolios.set_positions(ADMIN, pid, [(both, a), (alone, b)])
    book.portfolios.set_targets(ADMIN, pid, [TargetInput(a, D(50)), TargetInput(b, D(50))])
    report = book.planning.rebalance(VIEWER, pid)
    assert report.plan is not None
    assert report.plan.switches == []
    book.portfolios.set_targets(
        ADMIN, pid, [TargetInput(a, D(50)), TargetInput(b, D(50), buy_account_id=both)]
    )
    report = book.planning.rebalance(VIEWER, pid)
    assert report.plan is not None
    assert report.plan.switches == [Switch(a, both, b, both, D(400))]


# --------------------------------------------------------------------------- selling


def test_sale_of_an_amount_from_each_position(book: Book) -> None:
    """300 from each one. Fund, at 15: 20 units; 10 of a lot at 10 and 10 of one at 14: 240, and
    60 of gain. ETF at 100 with 2 of fee: 3.02 units, so 4: 398 - 4 x 90 = 38. The stock has only
    250. With 19 % typed: 11.40 and 7.22."""
    account = book.account("Broker")
    fund, etf, stock = (
        book.instrument(price="15"),
        book.instrument("etf", "100"),
        book.instrument("stock", "25"),
    )
    plan = book.instrument("pension_plan", "10")
    book.buy(account, fund, "10", "100", "2024-01-10")
    book.buy(account, fund, "30", "420", "2024-02-10")
    book.buy(account, etf, "10", "900", "2024-01-10")
    book.buy(account, stock, "10", "100", "2024-01-10")
    book.buy(account, plan, "100", "900", "2024-01-10")
    book.portfolios.set_broker_fee(ADMIN, account, FeeRule(D(2)))
    book.settings(tax_estimate_pct="19")
    report = book.planning.sale(VIEWER, ALL, D(300))
    assert [x.instrument_id for x in report.lines[:2]] == [etf, fund]  # the smallest gain first

    x = line(report, fund)
    assert x.outcome is not None
    assert (x.outcome.units, x.outcome.cost_base, x.outcome.gain) == (20, 240, 60)
    assert (x.available, x.fee, x.tax, x.outcome_all_accounts) == (600, 0, D("11.40"), None)
    x = line(report, etf)
    assert x.outcome is not None
    assert (x.outcome.units, x.outcome.proceeds, x.outcome.gain) == (4, 398, 38)
    assert (x.fee, x.tax) == (2, D("7.22"))
    x = line(report, stock)
    assert (x.available, x.outcome, x.tax) == (250, None, None)
    x = line(report, plan)
    assert (x.pension_plan, x.outcome) == (True, None)
    assert (report.no_fee, report.loss_use) == ([], {})


def test_all_of_a_fund(book: Book) -> None:
    # 3.33333333 x 3 = 9.99999999, shown as 10.00: asking for 10 sells it all.
    account = book.account("Broker")
    fund = book.instrument(price="3")
    book.buy(account, fund, "3.33333333", "9", "2024-01-10")
    x = line(book.planning.sale(VIEWER, ALL, D(10)), fund)
    assert x.outcome is not None
    assert (x.outcome.units, x.outcome.proceeds, x.outcome.gain) == (D("3.33333333"), 10, 1)
    assert line(book.planning.sale(VIEWER, ALL, D("10.01")), fund).outcome is None


def test_the_order_of_all_the_accounts(book: Book) -> None:
    """The example of the specification: 10 at 10 in account 1 and 10 at 20 in account 2.
    Selling 10 at 30 from the second gives 100 by account and 200 in one queue; the tax is of
    the second. An account of two holders is not in the queue."""
    one, two = book.account("One"), book.account("Two")
    both = book.account("Both", {book.one: "50", book.two: "50"})
    fund = book.instrument(price="30")
    book.buy(both, fund, "10", "10", "2023-01-10")
    book.buy(one, fund, "10", "100", "2024-01-10")
    book.buy(two, fund, "10", "200", "2024-06-10")
    book.settings(tax_estimate_pct="19")
    report = book.planning.sale(VIEWER, ALL, D(300))
    x = line(report, fund, two)
    assert x.outcome is not None
    assert x.outcome_all_accounts is not None
    assert (x.outcome.gain, x.outcome_all_accounts.gain, x.tax) == (100, 200, 38)
    assert x.year_after is not None
    assert x.year_after.gains == 200
    assert line(report, fund, both).outcome_all_accounts is None


def losing(book: Book) -> tuple[int, int, int]:
    """The year of the example of the specification: gains of 300 and 400 of dividends, and a
    fund that cost 1,000 and is worth 200."""
    account = book.account("Broker")
    fund, stock = book.instrument(price="2"), book.instrument("stock", "20")
    book.buy(account, fund, "100", "1000", "2024-01-10")
    book.buy(account, stock, "100", "1000", "2024-01-10")
    book.sell(account, stock, "20", "500", "2026-02-10")
    book.move(account, MovementType.DIVIDEND, "2026-03-10", "324", stock, tax=D(76))
    return account, fund, stock


def test_loss_example_of_the_specification(book: Book) -> None:
    account, fund, _ = losing(book)
    report = book.planning.sale(VIEWER, ALL, D(200))
    assert (report.year.gains, report.year.losses, report.year.income) == (300, 0, 400)
    assert report.loss_use == {}  # not without the common regime
    book.settings(tax_common_regime=True)
    report = book.planning.sale(VIEWER, ALL, D(200))
    assert report.loss_use == {(account, fund): LossUse(D(300), D(100), D(400))}
    x = line(report, fund)
    assert x.year_after is not None
    assert (x.year_after.gains, x.year_after.losses) == (300, 800)
    book.settings(default_country="FR")
    assert book.planning.sale(VIEWER, ALL, D(200)).loss_use == {}


def test_loss_after_the_losses_of_the_year_and_the_earlier_ones(book: Book) -> None:
    """With 380 lost already this year, the gains of 300 are gone and 80 of the 100 that income
    takes: only 20 are left for the 800. The 500 of 2023 wait; those of 2021 are over."""
    account, fund, stock = losing(book)
    book.sell(account, stock, "40", "20", "2026-04-10")  # cost 400
    book.settings(
        tax_common_regime=True, prior_losses={str(book.one): {"2023": "500", "2021": "900"}}
    )
    report = book.planning.sale(VIEWER, ALL, D(200))
    assert (report.year.gains, report.year.losses) == (300, 380)
    use = report.loss_use[(account, fund)]
    assert (use.against_gains, use.against_income, use.left) == (0, 20, 780)
    assert (use.prior_against_gains, use.prior_against_income, use.prior_left) == (0, 0, 500)


def test_each_holder_only_uses_their_own_earlier_losses(book: Book) -> None:
    """An account of the two; only the second has losses of 2023: they take 25 % of nothing and
    the gains of nobody, and the first keeps their own year for their half."""
    account = book.account("Both", {book.one: "50", book.two: "50"})
    fund, stock = book.instrument(price="2"), book.instrument("stock", "20")
    book.buy(account, fund, "100", "1000", "2024-01-10")
    book.buy(account, stock, "100", "1000", "2024-01-10")
    book.sell(account, stock, "20", "600", "2026-02-10")  # gain of 400: 200 each
    book.settings(tax_common_regime=True, prior_losses={str(book.two): {"2023": "1000"}})
    use = book.planning.sale(VIEWER, ALL, D(200)).loss_use[(account, fund)]
    assert (use.against_gains, use.left) == (400, 400)  # the loss of 800, 400 each
    assert (use.prior_against_gains, use.prior_left) == (0, 1000)
    alone = book.planning.sale(VIEWER, ReportScope("holder", book.one), D(100))
    assert alone.loss_use[(account, fund)].prior_left == 0


def test_the_report_of_a_holder_is_their_part(book: Book) -> None:
    """200 for who has half of the account: 400 are sold, 40 units at 10 that cost 800. Their
    part: 20 units, 200 and a loss of 200. The other holder has nothing in it."""
    account = book.account("Both", {book.one: "50", book.two: "50"})
    alone = book.account("Alone")
    fund, stock = book.instrument(price="10"), book.instrument("stock", "30")
    book.buy(account, fund, "100", "2000", "2024-01-10")
    book.buy(alone, stock, "10", "100", "2024-01-10")
    book.sell(alone, stock, "5", "150", "2026-02-10")  # 100 of gain, of the first
    book.settings(tax_common_regime=True)
    report = book.planning.sale(VIEWER, ReportScope("holder", book.one), D(200))
    x = line(report, fund)
    assert x.outcome is not None
    assert (x.available, x.outcome.units, x.outcome.proceeds) == (500, 20, 200)
    assert (x.outcome.gain, report.year.gains) == (-200, 100)
    assert report.loss_use[(account, fund)] == LossUse(D(100), D(0), D(100))
    other = book.planning.sale(VIEWER, ReportScope("holder", book.two), D(200))
    assert [x.instrument_id for x in other.lines] == [fund]
    assert other.year.gains == 0
    assert other.loss_use[(account, fund)] == LossUse(D(0), D(0), D(200))
    # in the household, each one uses half of the 400 against what is theirs
    whole = book.planning.sale(VIEWER, ALL, D(400))
    assert whole.loss_use[(account, fund)] == LossUse(D(100), D(0), D(300))


def test_repurchases_near_a_loss(book: Book) -> None:
    """An ETF, two months: from 15 April. A fund, a year: from 15 June 2025. Also what came by a
    switch and what another account of the same person bought; not what somebody else did."""
    account, second = book.account("Broker"), book.account("Second")
    other = book.account("Other", {book.two: "100"})
    etf, fund = book.instrument("etf", "10"), book.instrument(price="10")
    book.buy(account, etf, "100", "2000", "2024-01-10")
    book.buy(account, fund, "100", "2000", "2024-01-10")
    book.buy(second, etf, "1", "10", "2026-04-15")
    book.buy(second, etf, "1", "10", "2026-04-14")
    book.buy(other, etf, "1", "10", "2026-05-15")
    book.buy(account, fund, "1", "10", "2025-06-14")
    book.move(account, MovementType.TRANSFER_IN, "2025-06-15", "0", fund, "1", cost_override=D(9))
    report = book.planning.sale(VIEWER, ALL, D(100))
    assert line(report, etf, account).repurchases == [Repurchase(second, day("2026-04-15"), 2)]
    assert line(report, fund, account).repurchases == [Repurchase(account, day("2025-06-15"), 12)]
    assert line(report, etf, other).repurchases == ()  # a sale without a loss
    book.settings(repurchase_months_listed=1)
    report = book.planning.sale(VIEWER, ALL, D(100))
    assert line(report, etf, account).repurchases == []


def test_buying_what_was_sold_with_a_loss(book: Book) -> None:
    pid, (a, b, c, d), account = four(book, ("7000", "1000", "1500", "500"))
    book.sell(account, b, "10", "20", "2025-06-15")  # a year: inside. Cost 50
    book.sell(account, c, "1", "20", "2026-04-14")  # two months: outside
    book.sell(account, d, "1", "20", "2026-06-01")  # a gain
    report = book.planning.buy(VIEWER, pid, D(5000))
    assert report.plan is not None
    assert all(x.amount > 0 for x in report.plan.lines if x.instrument_id != a)
    assert report.sold_with_loss == [b]
    assert report.no_fee == [account]  # an ETF bought where no fee was written
    assert book.planning.rebalance(VIEWER, pid).sold_with_loss == [b]
    book.settings(default_country="FR")
    assert book.planning.buy(VIEWER, pid, D(5000)).sold_with_loss == []


def test_account_left_out_for_lack_of_a_rate(book: Book) -> None:
    good, bad = book.account("Good"), book.account("Bad", currency="CHF")
    fund, foreign = book.instrument(price="10"), book.instrument("etf", "5", currency="CHF")
    book.buy(good, fund, "10", "100", "2024-01-10")
    book.move(bad, MovementType.BUY, "2024-01-10", "-50", foreign, "10", currency="CHF")
    report = book.planning.sale(VIEWER, ALL, D(10))
    assert [x.instrument_id for x in report.lines] == [fund]
    assert report.missing == [Missing("fx", foreign, bad)]
    assert book.planning.sale(VIEWER, ReportScope("holder", book.two), D(10)).missing == []


def test_same_as_recording_the_sale(book: Book) -> None:
    """Criterion 4.d with the data of the user: the sale is recorded as it was worked out."""
    account = book.account("Broker")
    etf = book.instrument("etf", "33.37")
    book.buy(account, etf, "7", "100.01", "2024-01-10")
    book.buy(account, etf, "9", "250.03", "2024-02-10")
    book.portfolios.set_broker_fee(ADMIN, account, FeeRule(D(1), D("0.35"), D("1.20")))
    x = line(book.planning.sale(VIEWER, ALL, D(321)), etf)
    assert x.outcome is not None
    book.sell(account, etf, str(x.outcome.units), str(x.outcome.proceeds), TODAY.isoformat())
    calc: Calculator = book.services.summary.engine(VIEWER).calc
    recorded = calc.realized(Scope(ScopeKind.HOUSEHOLD), TODAY, TODAY)
    assert sum((g.gain_base for g in recorded), D(0)) == x.outcome.gain


def test_nothing_is_written(book: Book) -> None:
    """Criterion 4.e: the database is the same, row by row, after the three simulations. The
    engine may keep its daily values, which are a cache."""
    pid, _, _ = four(book, ("7000", "1000", "1500", "500"))

    def picture() -> dict[str, list[tuple[object, ...]]]:
        with book.services.factory() as s:
            return {
                name: [tuple(row) for row in s.execute(text(f'SELECT * FROM "{name}"'))]  # noqa: S608
                for name in m.Base.metadata.tables
                if not name.startswith("daily_")
            }

    before = picture()
    book.planning.buy(VIEWER, pid, D(1000))
    book.planning.rebalance(VIEWER, pid, with_sales=True)
    book.planning.sale(VIEWER, ReportScope("portfolio", pid), D(1000))
    assert picture() == before
    with book.services.factory() as s:
        assert s.scalar(select(func.count()).select_from(m.Movement)) == 4
