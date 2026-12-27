"""The report and forecast screens (SPEC 5.8, 5.11, 5.12, 9, 10) rendered with invented data.

The routes and services are tested elsewhere; here the data keys the templates read are fixed, so
a change of key breaks a test and not the page. Everything is invented (no real data).
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest
from starlette.datastructures import QueryParams

from app.api.render import make_environment
from app.i18n import translations
from tests.web.pagecheck import parse

NONCE = "n0nce"
EVIL = "<script>alert(1)</script>"
HREF = "/movements?from=2025-03-01&to=2025-03-31&counted=1&category=2&children=1"

CATEGORIES = [
    {
        "id": 1,
        "parent_id": None,
        "kind": "income",
        "name": "Salary demo",
        "full_name": "Salary demo",
        "archived": False,
        "assignable": True,
    },
    {
        "id": 2,
        "parent_id": None,
        "kind": "expense",
        "name": EVIL,
        "full_name": EVIL,
        "archived": False,
        "assignable": True,
    },
    {
        "id": 3,
        "parent_id": 2,
        "kind": "expense",
        "name": "Fuel demo",
        "full_name": "Fuel demo",
        "archived": False,
        "assignable": True,
    },
]
ACCOUNTS = [{"id": 1, "name": "Checking Demo", "archived": False, "track_cashflow": True}]
HOLDERS = [{"id": 5, "name": "Holder One", "archived": False}]
LOOKUPS = {"categories": CATEGORIES, "accounts": ACCOUNTS, "holders": HOLDERS}


def render(
    name: str, *, locale: str = "en", admin: bool = True, query: str = "", **ctx: Any
) -> str:
    tr = translations(locale)
    env = make_environment()
    request = SimpleNamespace(
        url=SimpleNamespace(path="/x"), query_params=QueryParams(query), state=SimpleNamespace()
    )
    base = {
        "request": request, "nonce": NONCE, "csrf_token": "tok", "locale": locale,
        "version": "0", "mode": "standalone", "base_path": "/base", "is_admin": admin,
        "is_viewer": True, "user": {"display_name": "A", "role": "admin" if admin else "viewer"},
        "gettext": tr.gettext, "ngettext": tr.ngettext, "_": tr.gettext,
    }  # fmt: skip
    return env.get_template(name).render(**base, **ctx)


def check(html: str) -> None:
    """The structural rules of SPEC 10, and every link under the base path."""
    page = parse(html)
    assert EVIL not in html
    for tag, attrs in page.tags:
        assert "style" not in attrs and "x-html" not in attrs, (tag, attrs)
        assert not any(n.startswith(("on", "hx-on")) for n in attrs), (tag, attrs)
        if tag == "script":
            assert attrs.get("nonce") == NONCE, attrs
        if tag == "a":
            href = attrs.get("href") or ""
            assert href.startswith(("/base/", "#")), href
    for form in page.forms:
        if (form["attrs"].get("method") or "get") == "post":
            assert form["csrf"], form["attrs"]


META = {
    "currency": "EUR",
    "period": {
        "kind": "month", "start": "2025-03-01", "end": "2025-03-31", "in_progress": True,
        "ref": "2025-03", "prev_ref": "2025-02", "next_ref": "2025-04",
    },
    "warnings": [
        "W_REPORT_IN_PROGRESS", {"code": "W_REPORT_UNASSIGNED_ACCOUNTS", "count": 2}
    ],
}  # fmt: skip


def row(cid: int | None, value: str, pct: str | None, **more: Any) -> dict[str, Any]:
    return {
        "category_id": cid, "level": 1, "name": None, "value": value, "pct": pct, "ref": "10.00",
        "diff": "1.00", "diff_pct": None, "href": HREF, "children": [], **more,
    }  # fmt: skip


BREAKDOWN = {
    **META,
    "income": {"total": "2600.00", "rows": [row(1, "2600.00", "100.00")]},
    "expense": {
        "total": "1504.00",
        "rows": [
            row(2, "90.00", "5.98", children=[row(3, "90.00", "5.98", level=2)]),
            row(None, "150.00", "9.97"),
        ],
    },
    "savings": "1096.00",
    "savings_rate": "42.15",
    "compare": {"mode": "prev", "start": "2025-02-01", "end": "2025-02-28"},
}

FIGURES = {"value": "5.00", "ref": "4.00", "diff": "1.00", "diff_pct": "25.00"}
NODE = {"category_id": 2, "name": EVIL, "value": "90.00", "href": HREF}

REPORTS: dict[str, dict[str, Any]] = {
    "breakdown": BREAKDOWN,
    "category": {
        **META, "category_id": 3, "side": "expense", "total": "780.00", "mean": "65.00",
        "max": {"month": "2025-03", "value": "90.00"},
        "min": {"month": "2024-04", "value": "60.00"}, "ytd": "240.00",
        "points": [{"month": "2025-03", "value": "90.00", "ma3": None, "href": HREF}],
    },
    "compare": {
        **META, "mode": "prev", "ref_start": "2025-02-01", "ref_end": "2025-02-28",
        "income": [], "expense": [{"category_id": 2, **FIGURES, "href": HREF}],
        "totals": {"income": FIGURES, "expense": FIGURES, "savings": FIGURES},
    },
    "flow": {
        **META, "total": "90.00",
        "left": [{**NODE, "key": "deficit", "label_kind": "deficit", "href": None}],
        "right": [{**NODE, "key": "expense:2", "label_kind": "category"}],
        "geometry": {
            "width": 900, "height": 480,
            "nodes": [
                {"key": "period", "column": "center", "label_kind": "period", "category_id": None,
                 "name": None, "x": "443.00", "y": "0.00", "width": "14.00", "height": "480.00",
                 "label_y": "240.00", "small": False},
                {"key": "expense:2", "column": "right", "label_kind": "category",
                 "category_id": 2, "name": EVIL, "x": "886.00", "y": "0.00", "width": "14.00",
                 "height": "480.00", "label_y": "240.00", "small": False},
            ],
            "links": [{"key": "expense:2", "column": "right", "label_kind": "category",
                       "d": "M0,0 L1,1 Z"}],
        },
    },
    "heatmap": {
        **META, "side": "expense", "months": ["2025-03"], "col_totals": ["90.00"],
        "total": "90.00",
        "rows": [{"category_id": 2, "total": "90.00",
                  "cells": [{"value": "90.00", "heat": 9, "href": HREF}]}],
    },
    "counterparties": {
        **META, "side": "expense", "total": "90.00",
        "rows": [{"key": "a" * 64, "label": EVIL, "count": 1, "value": "90.00", "pct": "100.00",
                  "href": HREF}],
        "others": {"count": 3, "value": "1.00", "pct": "1.00"},
    },
    "networth": {
        "currency": "EUR", "range": "1y", "group": "kind", "groups": ["cash", "fund"],
        "points": [{"date": "2025-03-31", "values": {"cash": "2880.00", "fund": "10000.00"},
                    "total": "12880.00"}],
    },
    "savings_rate": {
        "currency": "EUR", "end": "2025-03", "months": 12, "warnings": [],
        "points": [{"month": "2025-03", "income": "2600.00", "expense": "1504.00",
                    "savings": "1096.00", "rate": "42.15", "rate_12m": None, "href": HREF}],
    },
    "fixed_variable": {
        "currency": "EUR", "end": "2025-03", "months": 12, "warnings": [],
        "points": [{"month": "2025-03", "fixed": "103.99", "variable": "810.00",
                    "total": "913.99", "href": HREF}],
        "groups": [{"kind": "counterparty", "key": "b" * 64, "label": EVIL, "value": "103.99",
                    "href": HREF},
                   {"kind": "item", "key": None, "label": None, "value": "1.00", "href": None}],
    },
}  # fmt: skip


def report(tab: str, data: dict[str, Any], *, template: str = "", **kw: Any) -> str:
    return render(
        template or "reports/index.html", query=f"tab={tab}&account=1&category=3", data=data,
        tab=tab, lookups=LOOKUPS, categories=CATEGORIES, accounts=ACCOUNTS, holders=HOLDERS,
        export_query=[("account", "1")], today=date(2025, 4, 10), **kw,
    )  # fmt: skip


@pytest.mark.parametrize("locale", ["es", "en"])
@pytest.mark.parametrize("tab", sorted(REPORTS))
def test_report_tab(tab: str, locale: str) -> None:
    for template in ("reports/index.html", f"reports/_{tab}.html"):
        html = report(tab, REPORTS[tab], template=template, locale=locale)
        check(html)
        assert ("/base/reports/export?report=" + tab in html) is (tab != "networth")


def test_breakdown_offers_a_ring_next_to_the_table() -> None:
    html = report("breakdown", BREAKDOWN, template="reports/_breakdown.html", locale="es")
    check(html)
    assert html.count('data-chart-views="chart-breakdown-') == 2
    assert html.count('data-chart-view="doughnut" aria-pressed="false">Anillo<') == 2
    assert html.count('<table class="data">') == 2
    # A ring cannot show a negative amount: that side keeps the bars only.
    refunds = {"total": "-5.00", "rows": [row(2, "-5.00", "100.00")]}
    html = report("breakdown", {**BREAKDOWN, "expense": refunds})
    assert 'data-chart-views="chart-breakdown-income"' in html
    assert 'data-chart-views="chart-breakdown-expense"' not in html


def test_report_details() -> None:
    html = report("breakdown", BREAKDOWN, locale="es")
    assert "42,15&nbsp;%" in html and 'href="/base' + HREF.replace("&", "&amp;") + '"' in html
    assert 'data-toggle-rows="expense-2"' in html and 'data-parent="expense-2"' in html
    assert "(2)" in html  # accounts without holders
    assert 'class="num heat-9"' in report("heatmap", REPORTS["heatmap"])
    flow = report("flow", REPORTS["flow"])
    assert '<path class="link" d="M0,0 L1,1 Z">' in flow and "<svg" in flow
    empty = report("category", {**META, "category_id": None, "points": []})
    check(empty)
    assert "stat-value" not in empty


ITEM = {
    "id": 4, "direction": "expense", "name": EVIL, "amount": "100.00",
    "amount_kind": "variable", "amount_min": "80.00", "amount_max": None, "currency": "EUR",
    "recurrence": "months", "months": [3, 9], "first_due": "2025-03-01", "until": None,
    "next_due": "2025-09-01", "category_id": 2, "category_name": EVIL, "account_id": 1,
    "account_name": "Checking Demo", "holder_id": None, "holder_name": None,
    "origin": "detected", "tracked_from": "2025-01-01", "active": True,
}  # fmt: skip

POINT = {
    k: "1.00"
    for k in (
        "income", "expense", "income_low", "income_high", "expense_low", "expense_high",
        "conservative", "planned", "estimated", "estimated_low", "estimated_high",
    )
}  # fmt: skip


def scenarios(estimate: bool) -> dict[str, Any]:
    point = {**POINT, "month": "2025-04"}
    if not estimate:
        point.update(estimated=None, estimated_low=None, estimated_high=None)
    return {
        "currency": "EUR", "liquidity": "10000.00", "planned_expenses_horizon": "900.00",
        "coverage": "9100.00", "horizon_months": 12, "band": estimate, "points": [point],
        "unplanned": {"months": 12, "income": "50.00", "expense": "600.00", "accepted": False,
                      "provisional": False} if estimate else None,
        "warnings": [] if estimate else ["W_FORECAST_SHORT_HISTORY"],
    }  # fmt: skip


def test_projection_with_and_without_estimate() -> None:
    full = render("forecast/projection.html", data=scenarios(True))
    check(full)
    assert "chart-forecast-data" in full and "Range of the estimate" in full
    short = render("forecast/projection.html", data=scenarios(False))
    check(short)
    assert "Range of the estimate" not in short
    assert "three full months" in short


@pytest.mark.parametrize("admin", [True, False])
def test_items(admin: bool) -> None:
    html = render(
        "forecast/items.html", admin=admin,
        data={"currency": "EUR", "items": [ITEM], "repeated": [], "lookups": LOOKUPS},
    )  # fmt: skip
    check(html)
    assert 'id="planned-4"' in html
    assert ("data-item-edit=" in html) is admin
    assert ('action="/base/forecast/items"' in html) is admin
    assert ('action="/base/forecast/items/4/delete"' in html) is admin


@pytest.mark.parametrize("admin", [True, False])
def test_proposals(admin: bool) -> None:
    proposal = {
        "direction": "expense", "group_kind": "counterparty", "group_key": "c" * 64,
        "name": EVIL, "recurrence": "monthly", "months": [], "rule": "monthly:", "expected": "12.99",
        "amount_min": "12.99", "amount_max": "13.99", "amount_kind": "variable",
        "currency": "EUR", "first_due": "2025-05-03", "category_id": None,
        "category_name": None, "count": 1, "href": HREF,
        "movements": [{"id": 1, "date": "2025-03-03", "amount": "-13.99", "currency": "EUR",
                       "account_id": 1}],
    }  # fmt: skip
    data = {
        "section": "proposals", "currency": "EUR", "proposals": [proposal], "dismissed": [],
        "warnings": [], "lookups": LOOKUPS,
    }  # fmt: skip
    html = render("forecast/proposals.html", admin=admin, data=data)
    check(html)
    assert ('action="/base/forecast/proposals/accept"' in html) is admin
    assert ('name="group_key" value="' + "c" * 64 in html) is admin
    dismissed = {
        **data, "section": "dismissed", "proposals": [],
        "dismissed": [{"id": 8, "direction": "income", "group_kind": "category",
                       "group_key": "1", "label": "Salary demo", "created_at": "x"}],
    }  # fmt: skip
    fragment = render("forecast/_proposals.html", admin=admin, data=dismissed)
    check(fragment)
    assert ("/forecast/proposals/8/restore" in fragment) is admin


MOVEMENT = {
    "id": 9, "date": "2025-03-02", "amount": "-800.00", "currency": "EUR", "account_id": 1,
    "description": EVIL, "counterparty": None,
}  # fmt: skip
OCCURRENCE = {
    "item_id": 4, "name": "Rent demo", "direction": "expense", "due": "2025-03-01",
    "expected": "800.00", "currency": "EUR",
}  # fmt: skip
LINK_ROWS = {
    "proposals": {**OCCURRENCE, "movement_id": 9, "days": 1, "movement": MOVEMENT},
    "ambiguous": {**OCCURRENCE, "candidates": [{"movement_id": 9, "days": 1,
                                                "movement": MOVEMENT}]},
    "applied": {**OCCURRENCE, "id": 6, "movement_id": 9, "movement": MOVEMENT,
                "off_schedule": True},
    "dismissed": {**OCCURRENCE, "id": 7, "movement_id": 9, "movement": MOVEMENT,
                  "off_schedule": False},
}  # fmt: skip


@pytest.mark.parametrize("admin", [True, False])
@pytest.mark.parametrize("section", sorted(LINK_ROWS))
def test_actual_and_links(section: str, admin: bool) -> None:
    """The planned items and their links, in the month of the budget."""
    total = {"spent": "1.00", "budget": "2.00", "normal": "1.00", "closing": "2.00"}
    bar = {"spent": "50.00", "normal": "50.00", "budget": "100.00"}
    side = {"lines": [], "total": {**total, "over": False, "bar": bar}}
    planned = {
        "lines": [{**OCCURRENCE, "planned": "800.00", "actual": "0.00", "diff": "-800.00",
                   "status": "overdue", "link_id": None, "movement_id": None}],
        "pending": 0, "error_pct": "2.07", "warnings": [],
    }  # fmt: skip
    data = {
        "currency": "EUR", "month": "2025-03", "current": True, "past": False, "future": False,
        "saved": False, "prev": "2025-02", "next": "2025-04", "accepted": True,
        "too_short": False, "provisional": False, "unloaded_months": 0,
        "truncated": False,
        "income": side, "expense": side, "apart": [], "principal": None, "pending": [],
        "missing": [], "accounts": [], "changes": [], "possible": [], "answered": [],
        "observations": [], "loans_unlinked": 0,
        "contingency": {"category_id": None, "direction": "expense", "over": False, "bar": bar,
                        **total},
        "settle": None, "planned": planned,
        "lookups": {**LOOKUPS, "archived_categories": []},
        "links": {
            "from": "2025-01-01", "to": "2025-04-08", "section": section, "page": 1,
            "page_size": 50, "total": 60,
            "counts": {"proposals": 1, "ambiguous": 1, "applied": 1, "dismissed": 1},
            "rows": [LINK_ROWS[section]], "warnings": ["W_LINK_TRUNCATED"],
        },
    }  # fmt: skip
    html = render("budget/month.html", admin=admin, data=data)
    check(html)
    assert "page=2" in html
    assert ('method="post"' in html.split('id="links"')[1]) is admin
    assert ("/base/budget?item_id=" in html) is admin
    assert "style=" not in html


def test_calendar() -> None:
    event = {
        "source": "planned", "ref": 4, "kind": "expense", "name": EVIL, "expected": "100.00",
        "low": "80.00", "high": "130.00", "account_id": 1,
    }  # fmt: skip
    deposit = {**event, "source": "deposit", "kind": "deposit_maturity"}
    data = {
        "currency": "EUR", "start": "2025-04-10", "end": "2025-06-08",
        "past": [{"date": "2025-04-01", "status": "overdue", **event}],
        "days": [{"date": "2025-04-15", "events": [event, deposit]}],
        "totals": {"income": "4000.00", "expense": "2100.00"}, "warnings": [],
        "lookups": LOOKUPS,
    }  # fmt: skip
    html = render("forecast/calendar.html", data=data)
    check(html)
    assert "For information" in html and "Overdue" in html


def test_movements_note_for_a_report_link() -> None:
    data = {"items": [], "total": 0, "page": 1, "page_size": 50,
            "lookups": {**LOOKUPS, "instruments": []}}  # fmt: skip
    html = render(
        "movements/_results.html", data=data,
        query="from=2025-03-01&to=2025-03-31&holder=5&counted=1&account=1&account=2",
    )  # fmt: skip
    check(html)
    assert "ownership percentage" in html
    plain = render("movements/_results.html", data=data)
    assert "ownership percentage" not in plain
