"""«Without extraordinary movements», the savings rate chart and its list (SPEC 16.2.6)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.cashflow.service import CashflowService
from app.core.types import Actor, Role
from app.db import models as m
from tests.api.conftest import Harness
from tests.api.extra_book import TODAY, book, get_json, harness_at_today
from tests.web.pagecheck import check_page

HTML = {"Accept": "text/html"}
D = Decimal
MONTH = "period=month&ref=2025-03"
ADMIN = Actor(kind="user", id="1", role=Role.ADMIN)
VIEWER = Actor(kind="user", id="2", role=Role.VIEWER)
GUEST = Actor(kind="user", id="3", role=Role.GUEST)


@pytest.fixture
def harness(tmp_path: Path) -> Iterator[Harness]:
    h = harness_at_today(tmp_path / "data")
    yield h
    h.services.engine.dispose()


@pytest.fixture
def ids(harness: Harness) -> dict[str, int]:
    return book(harness)


def adds_up(whole: str, shown: str, aside: dict[str, Any]) -> None:
    assert D(shown) + D(aside["value"]) == D(whole)


def test_breakdown_and_compare(harness: Harness, ids: dict[str, int]) -> None:
    for path in ("breakdown", "compare"):
        extra = "&compare=prev" if path == "compare" else ""
        url = f"/reports/{path}.json?{MONTH}{extra}"
        whole = get_json(harness, url)
        assert "set_aside" not in whole
        assert get_json(harness, url + "&xo=0") == whole
        shown = get_json(harness, url + "&xo=1")
        aside = shown["set_aside"]
        assert aside["expense"]["value"] == "900.00"
        assert aside["expense"]["count"] == 1
        assert aside["income"]["value"] == "1000.00"
        for side in ("expense", "income"):
            href = aside[side]["href"]
            assert href.startswith("/movements?from=2025-03-01&to=2025-03-31")
            assert href.endswith("&extra=yes")
            if path == "breakdown":
                adds_up(whole[side]["total"], shown[side]["total"], aside[side])
            else:
                adds_up(whole["totals"][side]["value"], shown["totals"][side]["value"], aside[side])


def test_category(harness: Harness, ids: dict[str, int]) -> None:
    url = f"/reports/category/{ids['home']}.json?{MONTH}"
    whole, shown = get_json(harness, url), get_json(harness, url + "&xo=1")
    assert set(shown["set_aside"]) == {"expense"}
    # the table has the twelve months that end in March: only the 900 is marked in them
    adds_up(whole["total"], shown["total"], shown["set_aside"]["expense"])
    assert shown["set_aside"]["expense"]["value"] == "900.00"


def test_savings_rate_and_fixed_variable(harness: Harness, ids: dict[str, int]) -> None:
    for path, sides in (("savings-rate", {"expense", "income"}), ("fixed-variable", {"expense"})):
        whole = get_json(harness, f"/reports/{path}.json")
        shown = get_json(harness, f"/reports/{path}.json?xo=1")
        assert set(shown["set_aside"]) == sides
        key = "expense" if path == "savings-rate" else "total"
        total = sum(D(p[key]) for p in whole["points"])
        left = sum(D(p[key]) for p in shown["points"])
        assert left + D(shown["set_aside"]["expense"]["value"]) == total


def test_the_savings_rate_has_complete_months_only(harness: Harness, ids: dict[str, int]) -> None:
    for end in ("2025-04", "2025-09"):
        data = get_json(harness, f"/reports/savings-rate.json?end={end}")
        assert data["points"][-1]["month"] == "2025-03"


def test_the_other_reports_ignore_or_refuse_the_switch(
    harness: Harness, ids: dict[str, int]
) -> None:
    for path in ("flow", "heatmap", "counterparties"):
        r = harness.call("admin", "GET", f"/reports/{path}.json?{MONTH}&xo=1")
        assert r.status_code == 400, path
    for path in (
        f"breakdown.json?{MONTH}&xo=2",
        f"compare.json?{MONTH}&xo=yes",
        "savings-rate.json?xo=5",
    ):
        assert harness.call("admin", "GET", f"/reports/{path}").status_code == 400, path
    for path in ("breakdown.json", "savings-rate.json"):
        assert harness.call("guest", "GET", f"/reports/{path}?xo=1").status_code == 403


def test_export_follows_the_screen(harness: Harness, ids: dict[str, int]) -> None:
    def export(query: str) -> str:
        r = harness.call("admin", "GET", f"/reports/export?format=csv&{MONTH}&{query}")
        assert r.status_code == 200, r.text
        return str(r.content.decode("utf-8-sig"))

    assert '"1100,00"' in export("report=breakdown")
    assert '"200,00"' in export("report=breakdown&xo=1")
    # the flow has no switch: it says the same with it
    assert export("report=flow&xo=1") == export("report=flow")


def test_cashflow_service(harness: Harness, ids: dict[str, int]) -> None:
    service: CashflowService = harness.services.cashflow
    month = TODAY.replace(month=3, day=1)
    whole = service.month(month, VIEWER).stats
    shown = service.month(month, VIEWER, without_extraordinary=True).stats
    assert (whole.expense, shown.expense) == (D(1100), D(200))
    assert (whole.income, shown.income) == (D(3000), D(2000))
    assert service.month(month, VIEWER).stats == whole  # the two are not mixed up in the cache
    series = service.series(VIEWER, end_month=month, without_extraordinary=True)
    assert series[-1] == shown
    aside = service.set_aside(VIEWER, end_month=month, months=12)
    assert aside["expense"]["value"] == "900.00" and aside["income"]["count"] == 1
    assert str(aside["expense"]["href"]).endswith("&extra=yes")
    nothing = service.set_aside(VIEWER, end_month=month.replace(month=1), months=1)
    assert nothing["expense"] == {"value": "0.00", "count": 0, "href": None}
    with pytest.raises(PermissionError):
        service.set_aside(GUEST)


def test_pages(harness: Harness, ids: dict[str, int]) -> None:
    for tab in ("breakdown", "compare", "savings_rate", "fixed_variable", "category"):
        url = f"/reports?tab={tab}&xo=1"
        if tab not in ("savings_rate", "fixed_variable"):
            url += f"&{MONTH}"
        if tab == "category":
            url += f"&category_id={ids['home']}"
        r = harness.call("viewer", "GET", url, headers=HTML)
        check_page(r)
        assert "data-set-aside" in r.text and "&amp;extra=yes" in r.text, tab
        assert 'name="xo" value="1" checked' in r.text, tab
    plain = harness.call("admin", "GET", "/reports?tab=breakdown", headers=HTML)
    assert "data-set-aside" not in plain.text
    assert 'name="xo"' not in harness.call("admin", "GET", "/reports?tab=flow", headers=HTML).text
    for url in ("/cashflow", "/cashflow/2025-03"):
        check_page(harness.call("admin", "GET", url, headers=HTML))


def test_the_list_of_possible_extraordinary(harness: Harness, ids: dict[str, int]) -> None:
    """The 600 is proposed; the marked 900 and the one the user said no to are not."""
    notes = harness.services.reports.savings_notes(ADMIN, _series())
    assert [c["id"] for c in notes["candidates"]] == [ids["open"]]
    [found] = notes["candidates"]
    assert (found["value"], found["category"]) == ("600.00", "Invented home")
    assert notes["heaviest"]["month"] == "2025-03"
    with pytest.raises(PermissionError):
        harness.services.reports.savings_notes(GUEST, _series())

    page = harness.call("admin", "GET", "/reports?tab=savings_rate", headers=HTML)
    check_page(page)
    assert "/movements/extraordinary" in page.text
    assert f'name="ids[]" value="{ids["open"]}"' in page.text
    assert 'name="value" value="yes"' in page.text and 'name="value" value="no"' in page.text
    assert f'name="ids[]" value="{ids["said_no"]}"' not in page.text
    assert "&#34;min&#34;" in page.text or '"min": -100' in page.text
    reader = harness.call("viewer", "GET", "/reports?tab=savings_rate", headers=HTML)
    assert "=HYPERLINK Fake Fridge" in reader.text
    assert "/movements/extraordinary" not in reader.text


def _series() -> Any:
    from app.reports.service import SeriesQuery

    return SeriesQuery()


def test_the_list_of_possible_extraordinary_income(harness: Harness, ids: dict[str, int]) -> None:
    """1.1.2. A bonus of 5000, over the 2000 of a usual month, is proposed. The payroll never is."""
    page = harness.call("admin", "GET", "/reports?tab=savings_rate", headers=HTML)
    assert "income-candidates" not in page.text
    with harness.services.factory.begin() as s:
        row = s.get(m.Movement, ids["bonus"])
        assert row is not None
        row.extraordinary = None
        row.amount = Decimal(5000)
        row.counterparty = "=HYPERLINK Fake Bonus"
        s.flush()
        extra = m.Movement(
            account_id=row.account_id, type=row.type, trade_date=date(2025, 3, 10), seq=900,
            amount=Decimal("3000"), currency="EUR", origin=m.MovementOrigin.MANUAL,
            counterparty="Invented Employer", category_id=row.category_id,
            category_source=m.CategorySource.MANUAL,
        )  # fmt: skip
        s.add(extra)
    harness.services.data_changed()
    notes = harness.services.reports.savings_notes(ADMIN, _series())
    assert [c["id"] for c in notes["candidates"]] == [ids["open"]]
    assert [(c["id"], c["value"]) for c in notes["income"]] == [(ids["bonus"], "5000.00")]
    page = harness.call("admin", "GET", "/reports?tab=savings_rate", headers=HTML)
    check_page(page)
    assert 'id="income-candidates"' in page.text
    assert f'name="ids[]" value="{ids["bonus"]}"' in page.text
    reader = harness.call("viewer", "GET", "/reports?tab=savings_rate", headers=HTML)
    assert "=HYPERLINK Fake Bonus" in reader.text
    assert "/movements/extraordinary" not in reader.text
