"""What joins the parts of SPEC 16.2: the links of the reports to the movements, the mark set from
the savings rate and the switch of income and expenses. Invented data."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from tests.api.conftest import Harness
from tests.api.extra_book import book, get_json, harness_at_today
from tests.web.pagecheck import check_page

D = Decimal
HTML = {"Accept": "text/html"}
YEAR = "period=last12&ref=2025-03"


@pytest.fixture
def harness(tmp_path: Path) -> Iterator[Harness]:
    h = harness_at_today(tmp_path / "data")
    yield h
    h.services.engine.dispose()


@pytest.fixture
def ids(harness: Harness) -> dict[str, int]:
    return book(harness)


def linked(h: Harness, href: str) -> tuple[int, Decimal]:
    """(movements, net in absolute value) of the list a figure links to."""
    data = get_json(h, href)
    assert {x["currency"] for x in data["totals"]} <= {"EUR"}
    assert len(data["items"]) == min(data["total"], data["page_size"])
    return data["total"], abs(sum((D(t["counted"]) for t in data["totals"]), D(0)))


def test_every_row_of_the_counterparties_links_to_its_movements(
    harness: Harness, ids: dict[str, int]
) -> None:
    def check() -> dict[str, Any]:
        found = get_json(harness, f"/reports/counterparties.json?{YEAR}")
        for row in found["rows"]:
            assert linked(harness, row["href"]) == (row["count"], abs(D(row["value"]))), row
        return {r["label"]: r for r in found["rows"]}

    before = check()
    assert "cpt=" in before["SUPERMARKET TULIP"]["href"]
    screen = get_json(harness, "/counterparties")
    pair = screen["proposals"][0]
    keys = [pair["first"]["key"], pair["second"]["key"]]
    body = {"keys": keys, "name": "Tulip"}
    assert harness.call("admin", "POST", "/counterparties/merge", json_body=body).status_code == 201
    after = check()
    assert "cpg=" in after["Tulip"]["href"]
    href = after["Tulip"]["href"]
    page = harness.call("viewer", "GET", href, headers=HTML)
    check_page(page)
    assert harness.call("viewer", "GET", f"{href}&cpt={'g' * 64}").status_code == 400
    assert get_json(harness, "/movements?cpg=999")["total"] == 0
    export = harness.call("admin", "GET", href.replace("/movements?", "/movements/export?"))
    assert export.status_code == 200
    assert export.text.lower().count("tulip") >= 24


def test_what_is_set_aside_links_to_its_movements(harness: Harness, ids: dict[str, int]) -> None:
    for url in (
        f"/reports?tab=breakdown&{YEAR}&xo=1",
        "/cashflow?months=12&end_month=2025-03&xo=1",
        "/cashflow/2025-03?xo=1",
    ):
        data = url.replace("/reports?tab=breakdown&", "/reports/breakdown.json?")
        aside = get_json(harness, data)["set_aside"]
        assert linked(harness, aside["expense"]["href"]) == (1, D(900)), url
        assert linked(harness, aside["income"]["href"]) == (1, D(1000)), url
        check_page(harness.call("viewer", "GET", url, headers=HTML))
    whole = get_json(harness, "/cashflow/2025-03")
    assert "set_aside" not in whole
    shown = get_json(harness, "/cashflow/2025-03?xo=1")
    assert D(whole["stats"]["expense"]) - D(shown["stats"]["expense"]) == D(900)
    assert harness.call("viewer", "GET", "/cashflow?xo=2").status_code == 400


def test_the_mark_of_the_savings_rate_changes_the_reports(
    harness: Harness, ids: dict[str, int]
) -> None:
    def aside() -> str:
        found = get_json(harness, f"/reports/breakdown.json?{YEAR}&xo=1")
        return str(found["set_aside"]["expense"]["value"])

    assert aside() == "900.00"
    body = {"ids": [str(ids["open"])], "value": "yes"}  # as the page script sends it
    r = harness.call("admin", "POST", "/movements/extraordinary", json_body=body)
    assert r.status_code == 200, r.text
    assert aside() == "1500.00"
