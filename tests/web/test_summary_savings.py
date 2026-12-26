"""Summary savings (previous and current month, six-month trend), the cushion in the reports
and the short holder names of the account screens. Invented data only."""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.api.render import short_names
from app.auth.modes import Mode
from tests.api.conftest import Harness, build_harness

TODAY = date(2026, 1, 15)


def _post(h: Harness, path: str, body: dict[str, Any]) -> Any:
    r = h.call("admin", "POST", path, json_body=body)
    assert r.status_code in {200, 201}, (path, r.text)
    return r.json()


@pytest.fixture(scope="module")
def home(tmp_path_factory: pytest.TempPathFactory) -> Harness:
    h = build_harness(
        tmp_path_factory.mktemp("savings") / "data",
        Mode.STANDALONE,
        app_options={"today": lambda: TODAY},
    )
    bank = _post(h, "/institutions", {"name": "Invented Bank"})
    people = [
        _post(h, "/holders", {"display_name": name})["id"]
        for name in ("Robin Example", "Robin Sample")
    ]
    account = _post(
        h,
        "/accounts",
        {
            "institution_id": bank["id"],
            "name": "Everyday",
            "type": "current",
            "currency": "EUR",
            "holders": [{"holder_id": p, "share_pct": "50"} for p in people],
        },
    )
    for day, kind, amount in (
        ("2025-11-03", "contribution", "2000"),
        ("2025-12-03", "contribution", "2000"),
        ("2025-12-20", "withdrawal", "-500"),
        ("2026-01-03", "contribution", "1000"),
        ("2026-01-10", "withdrawal", "-1250"),
    ):
        _post(
            h,
            "/movements",
            {
                "account_id": account["id"],
                "type": kind,
                "trade_date": day,
                "amount": amount,
                "currency": "EUR",
            },
        )
    return h


def _json(h: Harness, path: str) -> Any:
    return h.call("admin", "GET", path, headers={"Accept": "application/json"}).json()


def test_summary_gives_previous_month_month_to_date_and_trend(home: Harness) -> None:
    savings = _json(home, "/")["savings"]
    assert Decimal(savings["last_month"]) == 1500
    assert Decimal(savings["current_month"]) == -250
    history = savings["history"]
    # it starts at the first month with movements, not six months back
    assert [p["month"] for p in history] == ["2025-11-01", "2025-12-01", "2026-01-01"]
    assert [Decimal(p["savings"]) for p in history] == [2000, 1500, -250]
    assert [p["partial"] for p in history] == [False, False, True]


def test_summary_page_shows_both_figures_and_the_chart_data(home: Harness) -> None:
    text = home.call("admin", "GET", "/").text
    assert 'data-chart-kind="savingsTrend"' in text
    block = re.search(r'id="data-savings-trend"[^>]*>(.*?)</script>', text, re.S)
    assert block is not None
    points = json.loads(block.group(1))["points"]
    assert [p["partial"] for p in points] == [False, False, True]
    assert Decimal(points[-1]["value"]) == -250
    assert "1,500.00" in text or "1.500,00" in text
    assert "Coverage of planned expenses" not in text


def test_cushion_is_on_the_savings_rate_report(home: Harness) -> None:
    summary = _json(home, "/")
    for headers in ({}, {"HX-Request": "true"}):
        text = home.call("admin", "GET", "/reports?tab=savings_rate", headers=headers).text
        assert 'id="cushion"' in text
    assert summary["horizon_months"] >= 1
    assert Decimal(summary["coverage"]) == Decimal(summary["liquidity"]) - Decimal(
        summary["planned_expenses_horizon"]
    )
    assert 'id="cushion"' not in home.call("admin", "GET", "/reports").text


def test_accounts_show_short_holder_names_with_the_full_one_for_readers(home: Harness) -> None:
    for path in ("/accounts", "/accounts/1"):
        text = home.call("admin", "GET", path).text
        assert '<span aria-hidden="true">Robin E.</span>' in text, path
        assert '<span class="sr-only">Robin Sample</span>' in text, path


def test_short_names() -> None:
    def holders(*names: str) -> list[dict[str, Any]]:
        return [{"id": i, "name": n} for i, n in enumerate(names)]

    assert short_names(holders("Robin Example", "Kim Sample")) == {0: "Robin", 1: "Kim"}
    assert short_names(holders("Robin Example", "robin Sample")) == {0: "Robin E.", 1: "robin S."}
    assert short_names(holders("Robin Sample", "Robin Stone", "Robin"))[0] == "Robin Sample"
    archived = [*holders("Robin Example"), {"id": 9, "name": "Robin Old", "archived": True}]
    assert short_names(archived)[0] == "Robin"


def test_the_new_chart_has_a_builder() -> None:
    script = Path(__file__).resolve().parents[2] / "app/web/static/js/app.js"
    assert "builders.savingsTrend" in script.read_text(encoding="utf-8")
