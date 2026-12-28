"""The pages of the portfolios over the real services and a small invented book: what the
stand-ins of `test_screens` cannot tell, that the pages read what the services answer."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.api.routes import load_all
from app.api.routes.common import EXPORT_GATE
from app.core.types import MovementType
from app.db.engine import write_generation
from tests.api.conftest import Harness
from tests.portfolios import planning_book
from tests.portfolios.planning_book import Book, D
from tests.web.pagecheck import check_page

load_all()
HTML = {"Accept": "text/html"}
JSON = {"Accept": "application/json"}


@pytest.fixture
def made(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Book, Harness]]:
    harnesses: list[Harness] = []
    build = planning_book.build_harness

    def keep(*args: Any, **kwargs: Any) -> Harness:
        harnesses.append(build(*args, **kwargs))
        return harnesses[-1]

    monkeypatch.setattr(planning_book, "build_harness", keep)
    book = Book(tmp_path / "data")
    yield book, harnesses[0]
    harnesses[0].services.engine.dispose()


def test_the_pages_over_the_real_services(made: tuple[Book, Harness]) -> None:
    book, h = made

    def post(path: str, body: dict[str, Any], who: str = "admin") -> Any:
        r = h.call(who, "POST", path, json_body=body, headers=JSON)
        assert r.is_success, (path, r.text)
        return r.json()

    def page(path: str, who: str = "viewer") -> str:
        r = h.call(who, "GET", path, headers=HTML)
        check_page(r)
        return str(r.text)

    def simulate(path: str, data: dict[str, str]) -> str:
        before = write_generation()
        r = h.call(
            "viewer",
            "POST",
            path,
            data={**data, "csrf_token": h.token("viewer")},
            headers={**HTML, "HX-Request": "true"},
        )
        assert r.status_code == 200, (path, r.text)
        assert write_generation() == before, path  # criterion 4.e
        return str(r.text)

    broker = book.account("Broker")
    other = book.account("Other broker")
    fund_a, fund_b = book.instrument(price="30"), book.instrument(price="10")
    stock = book.instrument("stock", "20")
    book.price(fund_a, "10", planning_book.day("2024-01-10"))
    book.price(fund_b, "10", planning_book.day("2024-01-10"))
    book.price(stock, "10", planning_book.day("2024-01-10"))
    book.buy(other, fund_a, "10", "50", "2023-01-10")
    book.buy(broker, fund_a, "100", "1000", "2024-01-10")
    book.buy(broker, fund_b, "100", "1500", "2024-01-10")
    book.buy(broker, stock, "200", "2000", "2024-01-10")
    book.sell(broker, stock, "20", "100", "2026-06-01")  # a loss inside the window
    book.move(broker, MovementType.DIVIDEND, "2026-03-10", "324", stock, tax=D(76))

    number = post("/portfolios", {"name": "Invented", "max_sale_cost": "1000"})["id"]
    positions = [f"{broker}:{i}" for i in (fund_a, fund_b, stock)]
    post(f"/portfolios/{number}/positions", {"positions": positions})
    targets = [(fund_a, "30"), (fund_b, "60"), (stock, "10")]
    post(
        f"/portfolios/{number}/targets",
        {"targets": [{"instrument_id": i, "target_pct": t} for i, t in targets]},
    )
    reference = post(
        "/portfolios/references", {"name": "Fixed", "kind": "fixed", "annual_rate_pct": "3"}
    )["id"]
    post(
        "/settings",
        {
            "tax_estimate_pct": "19",
            "tax_common_regime": True,
            "prior_losses": [{"holder_id": book.one, "year": 2024, "amount": "900"}],
        },
    )

    scope = f"portfolio:{number}"
    assert "Invented" in page("/portfolios")
    assert "Invented fund" in page(f"/portfolios/{number}", "admin")
    share = page(f"/portfolios/reports/allocation?scope={scope}&sales=1")
    assert 'id="rebalance-sales"' in share
    result = page(f"/portfolios/reports/result?scope={scope}")
    assert "Invented stock" in result
    comparison = page(
        f"/portfolios/reports/comparison?scope={scope}&reference_id={reference}&period=all"
    )
    assert 'data-pf-chart="comparison"' in comparison
    buy = simulate(f"/portfolios/{number}/buy", {"amount": "500"})
    assert "Invented fund" in buy
    sale = simulate("/portfolios/reports/sale", {"scope": "all", "amount": "200"})
    assert re.search(r"900[.,]00", sale)  # the losses of earlier years
    assert f"/accounts/{broker}" in sale

    for path in (
        "/portfolios/export",
        f"/portfolios/{number}/export",
        f"/portfolios/reports/result/export?scope={scope}",
        f"/portfolios/reports/comparison/export?scope={scope}&reference_id={reference}",
    ):
        EXPORT_GATE._ended.clear()
        r = h.call("viewer", "GET", path, headers=HTML)
        assert r.status_code == 200, (path, r.text)
        assert len(r.text.splitlines()) > 1, path
