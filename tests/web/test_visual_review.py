"""The visual review of 1.0.0rc4: what a cash account shows, the one current entry of the menu,
the Summary of an empty install, months and holder names, and the colours of a comparison of
expenses. Invented data only."""

from __future__ import annotations

import itertools
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.api.render import month_label
from app.auth.modes import Mode
from app.core.calc.reports import Flow, FlowNode
from app.reports.layout import LABEL_GAP, sankey_layout
from tests.api.conftest import Harness, build_harness
from tests.web.pagecheck import check_page

TODAY = date(2026, 1, 15)
HTML = {"Accept": "text/html"}


def _post(h: Harness, path: str, body: dict[str, Any]) -> Any:
    r = h.call("admin", "POST", path, json_body=body)
    assert r.status_code in {200, 201}, (path, r.text)
    return r.json()


def _text(h: Harness, path: str) -> str:
    r = h.call("admin", "GET", path, headers=HTML)
    assert r.status_code == 200, (path, r.status_code)
    check_page(r)
    return str(r.text)


def _english(h: Harness) -> None:
    r = h.call("admin", "POST", "/settings", json_body={"default_locale": "en"})
    assert r.status_code == 200, r.text


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Harness:
    h = build_harness(
        tmp_path_factory.mktemp("visual") / "data",
        Mode.INGRESS,
        app_options={"today": lambda: TODAY},
    )
    bank = _post(h, "/institutions", {"name": "Invented Bank"})
    people = [
        _post(h, "/holders", {"display_name": name})["id"]
        for name in ("Robin Example", "Kim Sample")
    ]
    owners = [{"holder_id": p, "share_pct": "50"} for p in people]
    for name, kind in (("Everyday", "current"), ("Card", "credit_card"), ("Funds", "brokerage")):
        _post(
            h,
            "/accounts",
            {
                "institution_id": bank["id"],
                "name": name,
                "type": kind,
                "currency": "EUR",
                "holders": owners,
            },
        )
    for day, kind, amount in (
        ("2025-12-03", "contribution", "3000"),
        ("2025-12-20", "withdrawal", "-500"),
        ("2026-01-10", "withdrawal", "-800"),
    ):
        _post(
            h,
            "/movements",
            {
                "account_id": 1,
                "type": kind,
                "trade_date": day,
                "amount": amount,
                "currency": "EUR",
            },
        )
    _post(
        h,
        "/assets",
        {
            "name": "Invented flat",
            "asset_class": "real_estate",
            "subtype": "home",
            "currency": "EUR",
            "model": "none",
            "acquired_on": "2020-03-01",
            "holders": owners,
        },
    )
    return h


@pytest.mark.parametrize("account", [1, 2])
def test_a_cash_account_shows_its_balance_and_no_positions(home: Harness, account: int) -> None:
    text = _text(home, f"/accounts/{account}")
    assert 'id="account-balance"' in text
    assert 'id="positions"' not in text
    # Nothing between accounts or in a deposit here: no zero «In transit» or «In deposit» line.
    assert "In transit" not in text
    assert "In deposit" not in text


def test_a_securities_account_keeps_its_positions(home: Harness) -> None:
    text = _text(home, "/accounts/3")
    assert 'id="positions"' in text
    assert 'id="account-balance"' not in text


def _current(text: str) -> list[str]:
    nav = text[text.index("<nav") : text.index("</nav>")]
    return re.findall(r'href="[^"]*?(/[a-z/_-]*)"[^>]*aria-current="page"', nav)


@pytest.mark.parametrize(
    "path",
    ["/cashflow/projection", "/loans/links", "/settings/providers", "/profiles/catalog", "/loans"],
)
def test_only_one_menu_entry_is_current(home: Harness, path: str) -> None:
    current = _current(_text(home, path))
    assert len(current) == 1 and current[0].endswith(path), current


def test_months_are_written_for_people() -> None:
    assert month_label("2026-11", "es") == "nov 2026"
    assert month_label("2026-11-01", "es", long=True) == "noviembre de 2026"
    assert month_label(date(2026, 12, 1), "en") == "Dec 2026"
    assert month_label("2026-12", "en", long=True) == "December 2026"
    assert month_label("unknown", "es") == "unknown"


def test_holders_are_shortened_in_assets_and_report_filters(home: Harness) -> None:
    for path in ("/assets", "/reports"):
        text = _text(home, path)
        assert '<span aria-hidden="true">Robin</span>&nbsp;' in text, path
        assert not re.search(r"50\.0000\s*%", text), path


def test_only_expenses_swap_the_colours_of_a_comparison(home: Harness) -> None:
    text = _text(home, "/cashflow/2026-01")
    rows = re.findall(r"<tr>\s*<th scope=\"row\">([^<]+)</th>(.*?)</tr>", text, re.S)
    marked = {label for label, cells in rows if "up-bad" in cells}
    assert marked == {"Gastos"}


def test_the_summary_with_data_has_no_empty_notice(home: Harness) -> None:
    text = _text(home, "/")
    assert 'id="empty-start"' not in text and 'id="returns"' in text


@pytest.mark.parametrize("who", ["admin", "viewer"])
def test_an_empty_summary_leads_to_first_steps(tmp_path: Path, who: str) -> None:
    h = build_harness(tmp_path / "data", Mode.INGRESS, app_options={"today": lambda: TODAY})
    try:
        r = h.call(who, "GET", "/", headers=HTML)
        assert r.status_code == 200
        check_page(r)
        assert 'id="empty-start"' in r.text
        assert 'id="returns"' not in r.text and 'id="networth"' not in r.text
        assert ("btn btn-primary" in r.text and "/welcome" in r.text) is (who == "admin")
        _english(h)
        assert "There is no data yet" in h.call(who, "GET", "/", headers=HTML).text
    finally:
        h.services.engine.dispose()


def test_labels_of_the_flow_diagram_do_not_cover_each_other() -> None:
    values = [Decimal(v) for v in (900, 1, 1, 1, 1)]
    left = tuple(FlowNode(f"k{i}", "category", i, v) for i, v in enumerate(values))
    total = sum(values, Decimal(0))
    drawn = sankey_layout(Flow(left, (), total), 900, 480)
    rows = [float(n.label_y) for n in drawn.nodes if n.column == "left"]
    assert all(b - a >= LABEL_GAP - 0.01 for a, b in itertools.pairwise(rows))
    assert rows[-1] <= drawn.height
