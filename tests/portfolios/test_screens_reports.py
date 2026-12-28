"""The pages of reports 5 to 7, the page «Review» and the yearly cost, over the real services: a
filled home, an empty one and one with things that are not known."""

from __future__ import annotations

import re
from collections.abc import Iterator
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete

from app.api.routes import load_all
from app.api.routes.common import EXPORT_GATE
from app.auth.modes import Mode
from app.core.types import MovementType
from app.db import models as m
from app.portfolios.types import ReviewLine
from tests.api.conftest import Harness, build_harness
from tests.portfolios import planning_book
from tests.portfolios.doubles import install
from tests.portfolios.planning_book import Book
from tests.web.pagecheck import check_page

load_all()
HTML = {"Accept": "text/html"}
JSON = {"Accept": "application/json"}
NEW = ("costs", "falls", "concentration", "review")


class Home:
    def __init__(self, h: Harness) -> None:
        self.h = h

    def get(self, path: str, who: str = "viewer") -> str:
        r = self.h.call(who, "GET", path, headers=HTML)
        check_page(r)
        return str(r.text)

    def post(self, path: str, body: dict[str, Any], who: str = "admin") -> Any:
        return self.h.call(who, "POST", path, json_body=body, headers=JSON)

    def made(self, path: str, body: dict[str, Any]) -> Any:
        r = self.post(path, body)
        assert r.is_success, (path, r.text)
        return r.json()

    def english(self) -> None:
        self.made("/settings", {"default_locale": "en"})


@pytest.fixture
def filled(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Book, Home]]:
    harnesses: list[Harness] = []
    build = planning_book.build_harness

    def keep(*args: Any, **kwargs: Any) -> Harness:
        harnesses.append(build(*args, **kwargs))
        return harnesses[-1]

    monkeypatch.setattr(planning_book, "build_harness", keep)
    book = Book(tmp_path / "data")
    home = Home(harnesses[0])
    home.english()
    yield book, home
    harnesses[0].services.engine.dispose()


def _portfolio(book: Book, home: Home, instruments: dict[int, str]) -> tuple[int, int]:
    """An account with 100 units of each instrument, all of them in a portfolio with targets."""
    account = book.account("Invented broker account")
    for instrument in instruments:
        book.buy(account, instrument, "100", "1000", "2024-01-10")
    number = home.made("/portfolios", {"name": "Invented"})["id"]
    home.made(
        f"/portfolios/{number}/positions",
        {"positions": [f"{account}:{i}" for i in instruments]},
    )
    rows = [{"instrument_id": i, "target_pct": t} for i, t in instruments.items()]
    home.made(f"/portfolios/{number}/targets", {"targets": rows})
    return number, account


def _fund(book: Book, price: str) -> int:
    fund = book.instrument(price=price)
    book.price(fund, "10", planning_book.day("2024-01-10"))
    return fund


def test_an_empty_home_opens_every_page(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "data", Mode.INGRESS)
    home = Home(h)
    home.english()
    for report in NEW:
        home.get(f"/portfolios/reports/{report}")
    for report in ("result", "comparison", "allocation", "sale"):
        home.get(f"/portfolios/reports/{report}")
    for report in ("costs", "falls", "concentration"):
        assert "There are no positions" in home.get(f"/portfolios/reports/{report}"), report
        EXPORT_GATE._ended.clear()
        r = h.call("viewer", "GET", f"/portfolios/reports/{report}/export", headers=HTML)
        assert (r.status_code, len(r.text.splitlines()) >= 1) == (200, True), report
    review = home.get("/portfolios/reports/review")
    assert review.count('<h2 id="review-') == 7
    h.services.engine.dispose()


def test_the_new_reports_on_a_filled_home(filled: tuple[Book, Home]) -> None:
    book, home = filled
    fund, other = _fund(book, "30"), _fund(book, "10")
    number, account = _portfolio(book, home, {fund: "50", other: "50"})
    book.move(account, MovementType.FEE, "2026-03-10", "-12", fund)
    scope = f"portfolio:{number}"

    costs = home.get(f"/portfolios/reports/costs?scope={scope}")
    assert f"/instruments/{fund}" in costs  # where the yearly cost is written
    assert "It costs" not in costs  # no figure while one is missing
    for instrument, pct in ((fund, "1.5"), (other, "0.2")):
        home.made(f"/instruments/{instrument}/annual-cost", {"pct": pct})
    costs = home.get(f"/portfolios/reports/costs?scope={scope}&return_pct=5")
    assert "It costs" in costs
    assert "In 10 years" in costs
    assert "already taken off" in costs

    falls = home.get(f"/portfolios/reports/falls?scope={scope}")
    assert 'data-pf-chart="falls"' in falls  # all there is, when no period is asked for
    assert "If shares and equity funds fell 40" in falls
    assert "fell 25" in home.get(f"/portfolios/reports/falls?scope={scope}&equity_drop_pct=25")
    assert "less than a year" in home.get(f"/portfolios/reports/falls?scope={scope}&period=ytd")

    concentration = home.get("/portfolios/reports/concentration")
    assert "same group" in concentration
    assert "not the real exposure" in concentration
    assert "Invented broker account" not in concentration  # by institution, not by account
    assert "Holder one" in concentration or "Deposit guarantee" not in concentration

    review = home.get(f"/portfolios/reports/review?scope={scope}")
    assert review.count('<h2 id="review-') == 7
    assert re.search(r"1,000.EUR", review)
    assert "fall of shares, 40" in review
    assert "data-pf-print" in review

    for report in ("costs", "falls", "concentration"):
        EXPORT_GATE._ended.clear()
        r = home.h.call(
            "viewer", "GET", f"/portfolios/reports/{report}/export?scope={scope}", headers=HTML
        )
        assert r.status_code == 200, (report, r.text)
        assert len(r.text.splitlines()) > 1, report


@pytest.mark.parametrize("unknown", ["price", "fx"])
def test_the_pages_say_what_is_not_known(filled: tuple[Book, Home], unknown: str) -> None:
    book, home = filled
    if unknown == "price":
        instrument = book.instrument()
    else:
        instrument = book.instrument(price="10", currency="USD")
        book.rate("USD", "1.25", "2024-01-01")
    number, _ = _portfolio(book, home, {instrument: "100"})
    if unknown == "fx":  # the rates go away after the portfolio was made
        with book.services.factory.begin() as session:
            session.execute(delete(m.FxRate))
    scope = f"portfolio:{number}"
    home.get(f"/portfolios/{number}", "admin")
    home.get(f"/instruments/{instrument}", "admin")
    path = f"/portfolios/reports/result{{}}?scope={scope}"
    assert "the result is" not in home.get(path.format(""))  # some are missing: no total
    EXPORT_GATE._ended.clear()
    table = home.h.call("viewer", "GET", path.format("/export"), headers=HTML).text
    assert "Total: not known" in table
    sale = home.h.call("viewer", "POST", "/portfolios/reports/sale", headers=HTML,
                       json_body={"amount": "10", "scope": scope})  # fmt: skip
    assert sale.status_code == 200
    assert "the gain or loss goes from" not in sale.text
    for report in ("result", "comparison", "allocation", "sale", *NEW):
        home.get(f"/portfolios/reports/{report}?scope={scope}")
    for report in ("costs", "falls", "concentration"):
        page = home.get(f"/portfolios/reports/{report}?scope={scope}")
        assert "What is missing" in page, report
        assert 'class="pf-answer"' not in page, report
    review = home.get(f"/portfolios/reports/review?scope={scope}")
    assert "What is missing" in review
    for path, data in (
        (f"/portfolios/{number}/buy", {"amount": "100"}),
        ("/portfolios/reports/sale", {"amount": "100", "scope": scope}),
    ):
        r = home.h.call(
            "viewer",
            "POST",
            path,
            data={**data, "csrf_token": home.h.token("viewer")},
            headers=HTML,
        )
        check_page(r)
        assert "What is missing" in r.text, path


def test_the_yearly_cost_of_an_instrument(filled: tuple[Book, Home]) -> None:
    book, home = filled
    fund, stock = book.instrument(price="10"), book.instrument("stock", "10")
    path = f"/instruments/{fund}/annual-cost"
    assert f'/instruments/{fund}/annual-cost"' in home.get(f"/instruments/{fund}")
    assert "annual-cost" not in home.get(f"/instruments/{stock}")
    assert 'id="annual-cost-form"' in home.get(path, "admin")
    assert 'id="annual-cost-form"' not in home.get(path, "viewer")
    fragment = home.h.call("admin", "GET", path, headers={**HTML, "HX-Request": "true"}).text
    assert "<html" not in fragment
    assert home.post(path, {"pct": "0.45"}, "viewer").status_code == 403
    assert home.post(path, {"pct": "21"}).status_code == 400
    assert home.post(path, {"pct": "0.45", "other": 1}).status_code == 400
    home.made(path, {"pct": "0.45"})
    assert 'value="0.45' in home.get(path, "admin")
    home.made(path, {})  # empty takes it away
    assert 'value="0.45' not in home.get(path, "admin")
    assert home.h.call("viewer", "GET", "/instruments/999/annual-cost").status_code == 404


def test_invalid_suppositions(filled: tuple[Book, Home]) -> None:
    _, home = filled
    for query in ("costs?return_pct=101", "falls?equity_drop_pct=-1", "review?scope=x"):
        r = home.h.call("viewer", "GET", f"/portfolios/reports/{query}", headers=JSON)
        assert r.status_code == 400, query
    home.get("/portfolios/reports/costs?return_pct=")  # a blank control without JavaScript
    assert home.h.call("guest", "GET", "/portfolios/reports/review").status_code == 403


def _line(report: str, code: str, **values: Any) -> ReviewLine:
    return ReviewLine(report, code, values)  # type: ignore[arg-type]


def test_every_sentence_of_the_review(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "data", Mode.INGRESS)
    home = Home(h)
    world, _, planning, analysis = install(h)
    home.english()
    day = date(2026, 1, 2)
    drop = {"equity_drop_pct": D(40), "equity_drop": D(100)}
    said = {
        ("result", "result_gain"): "The result is",
        ("result", "result_loss"): "The result is",
        ("result", "result_none"): "There are no positions",
        ("comparison", "comparison_reference_more"): "more.",
        ("comparison", "comparison_reference_less"): "less.",
        ("comparison", "comparison_same"): "worth the same",
        ("comparison", "comparison_none"): "There are no positions",
        ("allocation", "allocation_inside"): "within its margin",
        ("allocation", "allocation_outside"): "outside its margin",
        ("allocation", "allocation_portfolios"): "Portfolios with targets",
        ("sale", "sale_range"): "To take out",
        ("sale", "sale_short"): "No position is large enough",
        ("sale", "sale_none"): "There are no positions",
        ("costs", "costs_year"): "It costs",
        ("costs", "costs_none"): "There are no positions",
        ("falls", "falls_worst"): "The worst fall was",
        ("falls", "falls_never"): "It has not fallen",
        ("falls", "falls_short"): "less than a year",
        ("concentration", "concentration_largest"): "The largest position is",
        ("concentration", "concentration_none"): "There are no positions",
    }
    values: dict[str, Any] = {
        **drop,
        "total": D(5),
        "instrument_id": world.a,
        "gain": D(5),
        "difference": D(7),
        "outside": 1,
        "contribution": None,
        "switches": 1,
        "still_outside": 0,
        "groups_over": 2,
        "cut": 0,
        "portfolios": 2,
        "unknown": 0,
        "amount": D(1000),
        "smallest": D(-3),
        "largest": D(9),
        "pct": D(10),
        "peak_on": day,
        "trough_on": day,
        "over": 1,
        "guarantee_over": 0,
    }
    for (report, code), words in said.items():
        analysis.lines = [_line(report, code, **values)]
        assert words in home.get("/portfolios/reports/review"), code
    # a contribution over what the portfolio is worth (10,000) is not given
    for amount, given in (("9999", True), ("12345", False)):
        analysis.lines = [
            _line("allocation", "allocation_outside", **{**values, "contribution": D(amount)})
        ]
        page = home.get("/portfolios/reports/review?scope=portfolio:1")
        assert "outside its margin" in page
        assert (re.search(r"9,999|12,345", page) is not None) is given, amount
        assert ("switch between funds" in page) is not given  # the next thing to look at
    # what is only half solved, or compared up to another day, is said
    analysis.lines = [
        _line("allocation", "allocation_outside", **{**values, "still_outside": 1}),
        _line("comparison", "comparison_same", **{**values, "cut": 1, "end": day}),
    ]
    page = home.get("/portfolios/reports/review?scope=portfolio:1")
    assert "nearer to its targets" in page
    assert "back to their targets" not in page
    assert "Compared only up to" in page
    for amount, given in (("9999", True), ("12345", False)):
        planning.contribution = D(amount)
        page = home.get("/portfolios/reports/allocation?scope=portfolio:1")
        assert (re.search(r"9,999|12,345", page) is not None) is given, amount
    # what a reference pays out is named; without it, only the advice
    text = home.get("/portfolios/reports/comparison?scope=portfolio:1")
    assert "accumulating funds" in text
    analysis.paying = (world.b,)
    text = home.get("/portfolios/reports/comparison?scope=portfolio:1")
    assert "paid dividends" in text
    assert "Invented Fund B" in text
    assert "accumulating funds" not in text
    # «More options» says when something is not as it comes
    assert "Changed" not in home.get("/portfolios/1", "admin")
    assert "The portfolio (TWR)" in home.get("/portfolios/1", "admin")
    h.services.engine.dispose()
