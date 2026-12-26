"""Every form that edits something, used in the browser.

Two promises: saving a form without touching it works and changes nothing (a form that sends a
field its route refuses, or a figure in another format, fails here), and moving a category inside
another one works from the screen.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlalchemy import select

from app.db import models as m
from tests.e2e.conftest import Server, Watch, wait_js

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

#: Not business data: who did what, sessions, stored calculations and the bookkeeping of saves.
_IGNORED_TABLES = {"audit_log", "user_session", "daily_account_value", "daily_flow"}
_IGNORED_COLUMNS = {"revision", "updated_at", "last_seen_at", "last_used_at", "saved_at"}


def _content(server: Server) -> dict[str, list[tuple[str, ...]]]:
    found: dict[str, list[tuple[str, ...]]] = {}
    with server.harness.services.factory() as s:
        for table in m.Base.metadata.sorted_tables:
            if table.name in _IGNORED_TABLES:
                continue
            columns = [c for c in table.columns if c.name not in _IGNORED_COLUMNS]
            found[table.name] = sorted(
                tuple(f"{c.name}={v}" for c, v in zip(columns, row, strict=True))
                for row in s.execute(select(*columns))
            )
    return found


def _differences(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """The cells that changed, without the ones that rows of both sides share."""

    def cells(rows: list[tuple[str, ...]]) -> set[str]:
        return {cell for row in rows for cell in row}

    return [
        f"{name}: {sorted(cells(before[name]) ^ cells(after[name]))}"
        for name in before
        if before[name] != after[name]
    ]


def _save(page: Any, selector: str) -> None:
    """Open whatever hides the form and send it as its own button does."""
    form = page.locator(selector)
    assert form.count() == 1, selector
    form.evaluate(
        "(f) => { for (let n = f; n; n = n.parentElement) {"
        " if (n.tagName === 'DETAILS') { n.open = true; } n.hidden = false; } }"
    )
    invalid = form.evaluate(
        "(f) => Array.from(f.elements).filter((e) => e.willValidate && !e.checkValidity())"
        ".map((e) => e.name || e.id)"
    )
    assert invalid == [], (selector, invalid)
    with page.expect_response(lambda r: r.request.method == "POST") as sent:
        form.evaluate("(f) => f.requestSubmit(f.querySelector('button[type=submit]'))")
    assert sent.value.ok, (selector, sent.value.status, sent.value.text())
    page.wait_for_load_state("networkidle")


@pytest.mark.parametrize(
    ("path", "selector"),
    [
        ("/accounts/{account}", "#account-edit"),
        ("/institutions/{institution}", "#institution-edit"),
        ("/holders/{holder}", "#holder-edit"),
        ("/instruments/{instrument}", "#instrument-edit"),
        ("/indices/{series}", "#series-edit"),
        ("/assets/{asset}", "form.wealth-asset-form"),
        ("/assets/{asset}", "form[id^=val-] >> nth=0"),
        ("/loans/{loan}", "form.wealth-loan-form"),
        ("/loans/{loan}#tab-links", "#loan-assets-form"),
        ("/settings", "#settings-general"),
        ("/settings", "#settings-projection"),
        ("/settings", "#settings-suggestions"),
        ("/settings", "#settings-tolerances"),
        ("/settings", "#settings-deposits"),
        ("/categories", "form[data-submit=category-save] >> nth=0"),
        ("/categories", "form[data-submit=category-save]:has([data-role=parent]) >> nth=0"),
        ("/profiles/{profile}", "form[data-submit=profile-save]"),
    ],
)
def test_saving_a_form_without_touching_it_changes_nothing(
    admin_page: Any, server: Server, watch: Watch, path: str, selector: str
) -> None:
    page = admin_page
    page.goto(path.format(**server.ids))
    page.wait_for_load_state("networkidle")
    if page.locator(selector).count() == 0 and "[data-role=parent]" in selector:
        pytest.skip("no category of the user in the demo")
    if path == "/settings" or path.startswith("/profiles"):
        # the first save writes the defaults down, and sends a profile back to not verified
        _save(page, selector)
    before = _content(server)
    _save(page, selector)
    assert _differences(before, _content(server)) == []
    watch.check()


@pytest.mark.parametrize(
    ("path", "button", "selector"),
    [
        ("/movements?type=buy", "[data-edit-movement]", "#movement-form"),
        ("/movements?type=contribution", "[data-edit-movement]", "#movement-form"),
        ("/movements?type=withdrawal", "[data-edit-movement]", "#movement-form"),
        ("/forecast/items", "[data-item-edit]", "#item-form"),
        ("/categories/rules", "[data-action=rule-edit]", "#rule-form"),
    ],
)
def test_the_edit_button_fills_a_form_that_can_be_saved(
    admin_page: Any, server: Server, watch: Watch, path: str, button: str, selector: str
) -> None:
    page = admin_page
    if path == "/categories/rules":
        body = {
            "field": "description",
            "op": "contains",
            "value": "browser rule",
            "category_id": server.ids["category"],
            "sign": "negative",
        }
        made = server.harness.call("admin", "POST", path, json_body=body)
        assert made.status_code == 201, made.text
    page.goto(path)
    page.wait_for_load_state("networkidle")
    assert page.locator(button).count(), path
    page.locator(button).first.click()
    before = _content(server)
    _save(page, selector)
    assert _differences(before, _content(server)) == []
    watch.check()


def test_a_category_moves_inside_another_and_is_deleted(
    admin_page: Any, server: Server, watch: Watch
) -> None:
    page = admin_page
    with server.harness.services.factory.begin() as s:
        inner = m.Category(kind=m.CategoryKindEnum.EXPENSE, name="Browser inner", sort_order=901)
        outer = m.Category(kind=m.CategoryKindEnum.EXPENSE, name="Browser outer", sort_order=900)
        s.add_all([inner, outer])
        s.flush()
        inner_id, outer_id = inner.id, outer.id
    page.goto("/categories")
    form = page.locator(f"form[data-submit=category-save][data-id='{inner_id}']")
    form.evaluate("(f) => { f.closest('details').open = true; }")
    form.locator("[data-role=parent]").select_option(str(outer_id))
    with page.expect_navigation():
        form.locator("button[type=submit]").click()
    with server.harness.services.factory() as s:
        moved = s.get(m.Category, inner_id)
        assert moved is not None
        assert moved.parent_id == outer_id
    # The full name is what a drop-down shows, so two alike cannot be confused.
    page.goto("/movements")
    wait_js(page, "() => document.body.textContent.includes('Browser outer › Browser inner')")
    page.goto("/categories")
    button = page.locator(f"form[action$='/categories/{inner_id}/delete'] button")
    button.evaluate("(b) => { b.closest('details').open = true; }")
    page.on("dialog", lambda d: d.accept())
    with page.expect_navigation():
        button.click()
    wait_js(page, f"() => !document.querySelector('form[data-id=\"{inner_id}\"]')")
    with server.harness.services.factory.begin() as s:
        assert s.get(m.Category, inner_id) is None
        s.delete(s.get(m.Category, outer_id))
    watch.check()


def test_a_deposit_is_edited(admin_page: Any, server: Server, watch: Watch) -> None:
    page = admin_page
    h = server.harness
    created = h.call(
        "admin",
        "POST",
        "/movements",
        json_body={
            "account_id": server.ids["account"],
            "type": "withdrawal",
            "trade_date": "2025-11-03",
            "amount": "-1234.56",
            "currency": "EUR",
            "description": "Browser deposit",
        },
    )
    assert created.status_code == 201, created.text
    with h.services.factory() as s:
        mv = s.scalar(select(m.Movement).where(m.Movement.description == "Browser deposit"))
        assert mv is not None
        movement_id = mv.id
    marked = h.call(
        "admin",
        "POST",
        "/deposits",
        json_body={
            "movement_id": movement_id,
            "matures_on": date(2026, 11, 3).isoformat(),
            "rate_pct": "2.5",
            "withholding_pct": "19",
        },
    )
    assert marked.status_code in (200, 201), marked.text
    page.goto("/deposits")
    before = _content(server)
    _save(page, "form[id^=deposit-edit-] >> nth=0")
    assert _differences(before, _content(server)) == []
    watch.check()
