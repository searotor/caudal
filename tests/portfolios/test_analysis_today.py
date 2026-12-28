"""Costs, falls, concentration and the page «Review» over small invented books (SPEC 16.4.3).
The day of the books is 15 June 2026 and their prices are of the 12th."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.core.types import MovementType as T
from app.db import models as m
from app.portfolios.review import result_line, sale_line
from app.portfolios.service import PortfolioError, PortfolioInput, TargetInput
from app.portfolios.types import Missing, ReportScope, ResultLine, ResultReport, ReviewLine
from tests.portfolios.planning_book import ADMIN, GUEST, TODAY, VIEWER, Book, D, day

ALL = ReportScope("all")
OLD = date(2020, 1, 1)
YEAR_AGO = "2025-01-10"
CODES = {
    "result": {"result_gain", "result_loss", "result_none"},
    "comparison": {
        "comparison_reference_more", "comparison_reference_less", "comparison_same",
        "comparison_none",
    },
    "allocation": {"allocation_inside", "allocation_outside", "allocation_portfolios"},
    "sale": {"sale_range", "sale_short", "sale_none"},
    "costs": {"costs_year", "costs_none"},
    "falls": {"falls_worst", "falls_never", "falls_short"},
    "concentration": {"concentration_largest", "concentration_none"},
}  # fmt: skip


@pytest.fixture
def book(tmp_path: Path) -> Book:
    return Book(tmp_path)


def _cost(book: Book, instrument: int, pct: str) -> None:
    with book.services.factory.begin() as s:
        row = s.get(m.Instrument, instrument)
        assert row is not None
        row.annual_cost_pct = D(pct)


def _cash(book: Book, amount: str, shares: dict[int, str], kind: str = "current") -> int:
    account = book._add(
        m.Account(institution_id=book.bank, name=f"Cash {amount} {kind}", type=m.AccountType(kind),
                  currency="EUR", cash_tracking=True, counts_as_liquidity=True)
    )  # fmt: skip
    for holder, pct in shares.items():
        book._add(m.AccountHolder(account_id=account, holder_id=holder, share_pct=D(pct)))
    book.move(account, T.CONTRIBUTION if D(amount) > 0 else T.WITHDRAWAL, "2026-01-02", amount)
    return account


def _priced(book: Book, *prices: tuple[str, str], **kw: Any) -> int:
    found = book.instrument(**kw)
    for on, price in prices:
        book.price(found, price, on=day(on))
    return found


# ------------------------------------------------------------------ costs


def test_what_the_products_and_the_fees_cost_in_a_year(book: Book) -> None:
    """Fund: 100 u at 12 = 1200 at 1.5 %: 18. Share: 10 at 20 = 200 and no manager; 4 of buying
    it this year. Custody: 6. 28 of 1400: 2 %. A fee of thirteen months ago is out."""
    a = book.account("A")
    fund, share = book.instrument(price="12"), book.instrument("stock", price="20")
    _cost(book, fund, "1.5")
    book.buy(a, fund, "100", "1000", YEAR_AGO)
    book.move(a, T.BUY, "2026-02-02", "-204", share, "10", fee=D(4))
    book.move(a, T.FEE, "2025-06-15", "-50", fund)
    book.move(a, T.FEE, "2025-06-16", "-6")
    report = book.services.analysis.costs(VIEWER, ALL)
    assert [(x.instrument_id, x.value, x.annual_cost_pct, x.annual_cost, x.fees)
            for x in report.lines] == [
        (fund, 1200, D("1.5"), 18, 0), (share, 200, None, 0, 4),
    ]  # fmt: skip
    assert [report.products, report.unassigned_fees, report.fees] == [18, 6, 10]
    assert report.pct_of_value == 2
    assert (report.projection, report.missing) == (None, ())


def test_the_projection_needs_a_return_and_every_cost(book: Book) -> None:
    a = book.account("A")
    fund = book.instrument(price="10")
    book.buy(a, fund, "100", "1000", YEAR_AGO)
    costs = book.services.analysis.costs
    lacking = costs(VIEWER, ALL, D(10))
    assert lacking.missing == (Missing("annual_cost", fund),)
    assert (lacking.projection, lacking.pct_of_value) == (None, None)
    assert lacking.lines[0].annual_cost is None
    _cost(book, fund, "1")
    found = costs(VIEWER, ALL, D(10)).projection
    assert found is not None
    assert (found.years, found.with_costs, found.without_costs) == (
        10, 1000 * D("1.09") ** 10, 1000 * D("1.1") ** 10,
    )  # fmt: skip
    for bad in (D(-21), D(101), D("NaN"), D("Infinity")):
        with pytest.raises(PortfolioError, match="E_PORTFOLIO_VALUE"):
            costs(VIEWER, ALL, bad)


def test_the_costs_of_a_holder_are_their_share(book: Book) -> None:
    a = book.account("A", {book.one: "25", book.two: "75"})
    fund = book.instrument(price="10")
    _cost(book, fund, "1")
    book.buy(a, fund, "100", "1000", YEAR_AGO)
    book.move(a, T.FEE, "2026-01-02", "-8", fund)
    report = book.services.analysis.costs(VIEWER, ReportScope("holder", book.one))
    assert [report.products, report.fees] == [D("2.5"), 2]


# ------------------------------------------------------------------ falls


def _fallen(book: Book) -> int:
    """100 u: 10, then 20, 15, 20 and today 16. Shares; with 100 u at 10 of bonds that never move,
    the value goes 2000, 3000, 2500, 3000 and 2600."""
    a = book.account("A")
    fund = _priced(book, ("2025-01-10", "10"), ("2025-03-03", "20"), ("2025-05-05", "15"),
                   ("2025-09-01", "20"), ("2026-06-12", "16"))  # fmt: skip
    bonds = _priced(book, ("2025-01-10", "10"), ("2026-06-12", "10"))
    with book.services.factory.begin() as s:
        row = s.get(m.Instrument, bonds)
        assert row is not None
        row.asset_class = "fixed_income"
    book.buy(a, fund, "100", "1000", YEAR_AGO)
    book.buy(a, bonds, "100", "1000", YEAR_AGO)
    return a


def test_the_worst_fall_and_what_it_would_be_today(book: Book) -> None:
    """3000 -> 2500 is a sixth: 433.33 of the 2600 of today. Now 13.33 % under the highest. If
    shares fell 40 %, 640 of their 1600."""
    _fallen(book)
    report = book.services.analysis.falls(VIEWER, ALL, OLD, TODAY, D(40))
    assert [report.value, report.equity, report.equity_drop] == [2600, 1600, 640]
    assert report.worst is not None
    assert (report.worst.peak_on, report.worst.trough_on, report.worst.recovered_on) == (
        day("2025-03-03"), day("2025-05-05"), day("2025-09-01"),
    )  # fmt: skip
    assert round(report.worst.pct, 6) == D("-16.666667")
    assert report.worst_today is not None
    assert round(report.worst_today, 6) == D("433.333333")
    assert report.from_peak is not None
    assert round(report.from_peak, 6) == D("-13.333333")
    assert report.peak_on == day("2025-03-03")
    assert (report.points[0].on, report.points[-1].on) == (day("2025-01-09"), TODAY)
    assert report.missing == ()


def test_less_than_a_year_only_has_the_own_test(book: Book) -> None:
    _fallen(book)
    report = book.services.analysis.falls(VIEWER, ALL, day("2025-06-17"), TODAY, D(40))
    assert (report.worst, report.from_peak, report.points) == (None, None, ())
    assert report.missing == (Missing("history"),)
    assert report.equity_drop == 640
    whole = book.services.analysis.falls(VIEWER, ALL, day("2025-06-16"), TODAY, D(40))
    assert whole.missing == ()


def test_the_falls_are_kept_until_something_is_written(book: Book) -> None:
    a = _fallen(book)
    falls = book.services.analysis.falls
    first = falls(VIEWER, ALL, OLD, TODAY, D(40))
    assert falls(VIEWER, ALL, OLD, TODAY, D(40)) is first
    book.move(a, T.FEE, "2026-01-02", "-1")
    assert falls(VIEWER, ALL, OLD, TODAY, D(40)) is not first


def test_a_position_without_a_price_leaves_the_falls_without_figures(book: Book) -> None:
    a = _fallen(book)
    bare = book.instrument()
    book.buy(a, bare, "10", "100", "2026-01-02")
    report = book.services.analysis.falls(VIEWER, ALL, OLD, TODAY, D(40))
    assert report.missing == (Missing("price", bare, a, TODAY),)
    assert (report.worst, report.points) == (None, ())
    for bad in (D(-1), D(101), D("NaN")):
        with pytest.raises(PortfolioError, match="E_PORTFOLIO_VALUE"):
            book.services.analysis.falls(VIEWER, ALL, OLD, TODAY, bad)


# ------------------------------------------------------------------ concentration


def test_the_weights_of_the_positions_and_the_guarantee_of_the_cash(book: Book) -> None:
    """Fund 600 and a share in dollars, 10 at 50 dollars of 0.80: 400. Limit of 50 %.
    Cash: 150000 shared 60/40 and 20000 of the first: 110000 and 60000, with a limit of 100000."""
    book.settings(concentration_limit_pct="50")
    book.rate("USD", "1.25", "2025-01-01")
    a = book.account("A")
    fund = book.instrument(price="6")
    share = book.instrument("stock", price="50", currency="USD")
    book.buy(a, fund, "100", "500", YEAR_AGO)
    book.move(a, T.BUY, YEAR_AGO, "-400", share, "10", currency="USD")
    _cash(book, "150000", {book.one: "60", book.two: "40"})
    _cash(book, "20000", {book.one: "100"}, "savings")
    ask = book.services.analysis.concentration
    report = ask(VIEWER, ALL)
    assert [(x.key, x.value, x.pct, x.over) for x in report.by_instrument] == [
        (str(fund), 600, 60, True), (str(share), 400, 40, False),
    ]  # fmt: skip
    assert [(x.key, x.pct) for x in report.by_currency] == [("EUR", 60), ("USD", 40)]
    assert [(x.key, x.pct) for x in report.by_class] == [("equity", 100)]
    assert [(x.key, x.over) for x in report.by_institution] == [(str(book.bank), True)]
    assert (report.total, report.missing) == (1000, ())
    assert [(x.holder_id, x.amount, x.over) for x in report.guarantee] == [
        (book.one, 110000, True), (book.two, 60000, False),
    ]  # fmt: skip
    second = ask(VIEWER, ReportScope("holder", book.two))
    assert [x.holder_id for x in second.guarantee] == [book.two]
    assert second.by_instrument == ()


def test_an_open_deposit_is_guaranteed_too(book: Book) -> None:
    """1000 of which 400 are in a term deposit of the same bank: still 1000."""
    account = _cash(book, "1000", {book.one: "100"})
    opened = book.move(account, T.WITHDRAWAL, "2026-02-02", "-400")
    book._add(m.Deposit(account_id=account, open_movement_id=opened, currency="EUR",
                        created_by="user:1", principal=D(400), opened_on=day("2026-02-02"),
                        matures_on=day("2026-12-01")))  # fmt: skip
    found = book.services.analysis.concentration(VIEWER, ALL).guarantee
    assert [(x.holder_id, x.amount) for x in found] == [(book.one, 1000)]


def test_cash_without_an_exchange_rate_is_said(book: Book) -> None:
    account = _cash(book, "100", {book.one: "100"})
    book.move(account, T.CONTRIBUTION, "2026-02-02", "50", currency="USD")
    ask = book.services.analysis.concentration
    gone = (Missing("fx", account_id=account, on=day("2026-02-02")),)
    assert ask(VIEWER, ALL).missing == gone
    assert ask(VIEWER, ReportScope("holder", book.two)).missing == ()


# ------------------------------------------------------------------ review


def _codes(lines: Any) -> list[str]:
    return [x.code for x in lines]


def _review(book: Book, scope: ReportScope = ALL) -> dict[str, ReviewLine]:
    lines = book.services.analysis.review(VIEWER, scope)
    assert [x.report for x in lines] == list(CODES)
    for x in lines:
        assert x.code == "unknown" or x.code in CODES[x.report]
        assert (x.code == "unknown") <= bool(x.missing)
        assert x.code != "unknown" or not x.values
    return {x.report: x for x in lines}


def test_the_review_of_nothing(book: Book) -> None:
    found = _review(book)
    assert _codes(found.values()) == [
        "result_none", "unknown", "unknown", "sale_none", "costs_none", "falls_short",
        "concentration_none",
    ]  # fmt: skip
    assert found["comparison"].missing == (Missing("reference"),)
    assert found["allocation"].missing == (Missing("targets"),)


def test_the_review_of_a_portfolio(book: Book) -> None:
    """The fund of `_fallen`, bought at 10 and now at 16, with targets of 50 and 50 and a fixed
    reference. In twelve months: from 1500 + 1000 to 1600 + 1000."""
    account = _fallen(book)
    held = [(a, i) for a, i in book.portfolios.free_positions(VIEWER) if a == account]
    fund, bonds = (i for _, i in held)
    for i in (fund, bonds):
        _cost(book, i, "1")
    with book.services.factory.begin() as s:
        reference = m.Reference(name="Fixed", kind=m.ReferenceKind.FIXED, annual_rate_pct=D(0))
        s.add(reference)
        s.flush()
        reference_id = reference.id
    pid = book.portfolios.create(ADMIN, PortfolioInput("Mine", reference_id=reference_id))
    book.portfolios.set_positions(ADMIN, pid, held)
    book.portfolios.set_targets(ADMIN, pid, [TargetInput(fund, D(50)), TargetInput(bonds, D(50))])
    found = _review(book, ReportScope("portfolio", pid))
    assert _codes(found.values()) == [
        "result_gain", "comparison_reference_less", "allocation_outside", "sale_range",
        "costs_year", "falls_worst", "concentration_largest",
    ]  # fmt: skip
    assert (found["result"].values["total"], found["result"].values["instrument_id"]) == (100, fund)
    assert found["comparison"].values["difference"] == 100
    outside = found["allocation"].values
    # 1600 and 1000: 300 from one fund to the other
    assert (outside["outside"], outside["switches"], outside["switched"]) == (2, 1, 300)
    sale = found["sale"].values  # 1000 of the fund: 62.5 u that cost 625; of the bonds, 0
    assert (sale["smallest"], sale["largest"], sale["positions"]) == (0, 375, 2)
    assert found["costs"].values["total"] == 26
    assert found["concentration"].values["instrument_id"] == fund
    everything = _review(book)["allocation"]
    assert everything.values == {"portfolios": 1, "outside": 1, "unknown": 0}
    other = _review(book, ReportScope("holder", book.two))["allocation"]
    assert other.missing == (Missing("targets"),)


def _result_line(instrument: int, gain: int) -> ResultLine:
    z = D(0)
    return ResultLine(1, instrument, z, z, z, z, z, D(gain), z, D(gain), None, None)


def test_the_review_answers_as_the_reports_do() -> None:
    """Whatever its sign, the position of most weight; the gain by the order of the account; the
    fees alone are a cost too."""
    lines = [_result_line(i, gain) for i, gain in enumerate((150, 150, -200), 1)]
    report = ResultReport(ALL, OLD, OLD, tuple(lines), D(0), D(100), None, None)
    assert result_line(report).values["instrument_id"] == 3
    fees = ResultReport(ALL, OLD, OLD, (), D(25), D(-25), None, None)
    assert (result_line(fees).code, result_line(fees).values["instrument_id"]) == (
        "result_loss",
        None,
    )
    one = SimpleNamespace(
        pension_plan=False,
        outcome=SimpleNamespace(gain=D(333)),
        outcome_all_accounts=SimpleNamespace(gain=D(433)),
    )
    sale = sale_line(SimpleNamespace(missing=[], lines=[one], amount=D(1000)))  # type: ignore[arg-type]
    assert (sale.values["smallest"], sale.values["largest"]) == (333, 333)


def test_the_review_tells_cash_over_the_guarantee_without_positions(book: Book) -> None:
    _cash(book, "150000", {book.one: "100"})
    found = _review(book)["concentration"]
    assert (found.code, found.values["instrument_id"], found.values["guarantee_over"]) == (
        "concentration_largest",
        None,
        1,
    )


def test_what_is_not_known_has_no_figure_in_the_review(book: Book) -> None:
    account = _fallen(book)
    bare = book.instrument()
    book.buy(account, bare, "10", "100", "2026-01-02")
    found = _review(book)
    for report in ("result", "sale", "costs", "falls", "concentration"):
        assert found[report].code == "unknown", report
        assert any(x.code == "price" and x.instrument_id == bare for x in found[report].missing)


def test_who_may_ask_and_for_what(book: Book) -> None:
    a = book.services.analysis
    for ask in (
        lambda who, scope: a.costs(who, scope),
        lambda who, scope: a.falls(who, scope, OLD, TODAY, D(40)),
        lambda who, scope: a.concentration(who, scope),
        lambda who, scope: a.review(who, scope),
    ):
        with pytest.raises(PermissionError):
            ask(GUEST, ALL)
        with pytest.raises(PortfolioError, match="E_NOT_FOUND"):
            ask(VIEWER, ReportScope("portfolio", 99))
