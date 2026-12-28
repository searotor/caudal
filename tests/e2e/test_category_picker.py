"""The category picker and the movement lists in a real browser (SPEC 16.2): keyboard, touch and
accessibility of the picker, totals of every page, and a selection that stays on its page."""

from __future__ import annotations

import json
import os
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qs

import pytest

from tests.e2e.conftest import Server, Watch, attach, sign_in, wait_js
from tests.e2e.test_accessibility import RUN, VENDOR

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

JSON = {"Accept": "application/json"}
PANEL = ".picker-panel"
TRIGGER = "#bulk-category-picker"


@pytest.fixture
def admin(admin_page: Any) -> Any:
    admin_page.set_viewport_size({"width": 1280, "height": 900})
    return admin_page


def _value(page: Any, select: str = "#bulk-category") -> str:
    return page.evaluate("(s) => { const e = document.querySelector(s); "
                         "return e.selectedIndex < 0 ? null : e.value; }", select)  # fmt: skip


def _active(page: Any) -> str:
    return str(page.locator(f"{PANEL} .picker-option.on > b").inner_text())


def _axe(page: Any) -> list[str]:
    result = page.evaluate(
        RUN, {"runOnly": {"type": "tag", "values": ["wcag2a", "wcag2aa", "wcag21aa"]}}
    )
    return [v["id"] for v in result["violations"] if v["impact"] in ("serious", "critical")]


def test_picker_with_the_keyboard(admin: Any, watch: Watch) -> None:
    page = admin
    page.goto("/movements")
    assert _value(page) is None
    assert page.inner_text(TRIGGER) == "Elige una categoría"
    page.focus(TRIGGER)
    page.keyboard.press("Enter")
    page.wait_for_selector(f"{PANEL} [role=option]")
    assert page.evaluate("() => document.activeElement.id") == "picker-search"
    first = _active(page)
    page.keyboard.press("ArrowDown")
    assert _active(page) != first
    page.keyboard.press("Home")
    assert _active(page) == first
    page.keyboard.press("End")
    assert _active(page) == "Sin categoría"
    # a category with subcategories opens them; it is not chosen
    parent = page.locator(f"{PANEL} [role=option]:has(small)").first
    name = parent.locator("b").inner_text()
    parent.click()
    assert page.locator(f"{PANEL} .picker-option.back b").inner_text() == name
    assert _value(page) is None
    page.keyboard.press("Backspace")
    assert page.locator(f"{PANEL} .picker-option.back").count() == 0
    # the search reads the whole name, without accents or capitals
    page.keyboard.type("VEHICULO")
    found = page.locator(f"{PANEL} [role=option] b").all_inner_texts()
    assert found
    assert all("Vehículo" in text for text in found)
    assert " › " in found[0]
    page.keyboard.press("Enter")
    assert page.locator(PANEL).is_hidden()
    assert page.inner_text(TRIGGER) == found[0]
    assert _value(page)
    assert page.evaluate("() => document.activeElement.id") == "bulk-category-picker"
    page.keyboard.press("Enter")
    page.wait_for_selector(f"{PANEL} [role=option]")
    page.keyboard.press("Escape")
    assert page.locator(PANEL).is_hidden()
    assert page.evaluate("() => document.activeElement.id") == "bulk-category-picker"
    # «No category» is a choice of its own, not the same as nothing chosen
    page.click(TRIGGER)
    page.locator(f"{PANEL} .picker-option.clear").click()
    assert _value(page) == ""
    assert page.inner_text(TRIGGER) == "Sin categoría"
    watch.check()


def test_opening_the_picker_never_moves_the_page(admin: Any, watch: Watch) -> None:
    page = admin
    page.goto("/movements/review")
    page.wait_for_load_state("networkidle")
    trigger = page.locator(".review-assign .picker-trigger").first
    trigger.scroll_into_view_if_needed()
    before = page.evaluate("() => window.scrollY")
    trigger.click()
    page.wait_for_selector(f"{PANEL} [role=option]")
    assert page.evaluate("() => window.scrollY") == before
    box = page.locator(PANEL).bounding_box()
    assert box
    assert box["y"] >= 0
    assert box["y"] + box["height"] <= page.viewport_size["height"]


@pytest.mark.parametrize("width", [390, 1280])
def test_picker_is_accessible(chromium: Any, server: Server, watch: Watch, width: int) -> None:
    server.set_locale("es")
    context = chromium.new_context(
        base_url=server.url,
        viewport={"width": width, "height": 844},
        has_touch=width < 600,
        is_mobile=width < 600,
    )
    try:
        page = context.new_page()
        attach(page, watch)
        page.add_init_script(path=str(VENDOR / "axe.min.js"))
        sign_in(page, server)
        page.goto("/movements/review")
        trigger = page.locator(".review-assign .picker-trigger").first
        if width < 600:
            trigger.tap()
        else:
            trigger.click()
        page.wait_for_selector(f"{PANEL} [role=option]")
        assert _axe(page) == []
        heights = page.evaluate(
            "() => [...document.querySelectorAll('.picker-option')]"
            ".map((e) => e.getBoundingClientRect().height)"
        )
        assert min(heights) >= 44
        assert trigger.bounding_box()["height"] >= 44
        box = page.locator(PANEL).bounding_box()
        assert box["x"] >= 0
        assert box["x"] + box["width"] <= width
        focused = page.evaluate("() => document.activeElement.id")
        if width < 600:
            # a sheet over the whole width; the keyboard waits for a tap on the search box
            assert box["width"] == width
            assert box["y"] + box["height"] <= 844
            assert focused != "picker-search"
            chosen = page.locator(f"{PANEL} [role=option]:not(:has(small))").first
            text = chosen.locator("b").inner_text()
            chosen.tap()
            assert page.locator(PANEL).is_hidden()
            assert trigger.inner_text() == text
        else:
            assert focused == "picker-search"
        assert page.evaluate(
            "() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"
        )
        watch.check()
    finally:
        context.close()


def test_a_suggestion_shows_its_full_name_and_the_rows_get_the_picker_once(
    admin: Any, watch: Watch
) -> None:
    page = admin
    page.goto("/movements/review")
    selects = page.locator(".review-assign select")
    assert page.locator(".review-assign .picker-trigger").count() == selects.count()
    preset = page.evaluate(
        "() => [...document.querySelectorAll('.review-assign select')]"
        ".filter((s) => s.value).map((s) => [s.options[s.selectedIndex].text.trim(),"
        " s.pickerTrigger.textContent.trim()])"
    )
    assert all(option == shown for option, shown in preset)
    # a part loaded by HTMX gets it too, without doubling the others
    page.click("nav.tabs a >> nth=0")
    wait_js(page, "() => document.querySelectorAll('.htmx-settling, .htmx-request').length === 0")
    wait_js(
        page,
        "() => document.querySelectorAll('.review-assign .picker-trigger').length === "
        "document.querySelectorAll('.review-assign select').length",
    )
    watch.check()


def _ticked(page: Any) -> list[str]:
    return page.evaluate(
        "() => [...document.querySelectorAll('input[name=\"ids[]\"]:checked')].map((e) => e.value)"
    )


def test_the_selection_never_leaves_the_page(admin: Any, watch: Watch) -> None:
    page = admin
    page.goto("/movements")
    header = page.locator("[data-select-page=bulk-form]")
    apply = page.locator("#bulk-form .selection-row .btn-primary")
    counter = page.locator("#bulk-form [data-selection-count]")
    rows = page.locator("input[type=checkbox][name='ids[]']")
    header.check()
    assert len(_ticked(page)) == rows.count() == 50
    assert counter.inner_text() == "50 movimientos seleccionados"
    assert apply.is_disabled()  # no category yet
    rows.first.uncheck()
    assert header.evaluate("(e) => e.indeterminate && !e.checked")
    assert counter.inner_text() == "49 movimientos seleccionados"

    page.click("#movements-results nav.pagination a[rel=next]")
    wait_js(page, "() => location.search.includes('page=2')")
    wait_js(page, "() => !document.querySelector('.htmx-settling')")
    wait_js(page, "() => document.querySelector('[data-select-page]').hidden === false")
    assert _ticked(page) == []
    assert not header.is_checked()
    assert counter.inner_text().startswith("Selecciona movimientos")

    header.check()
    header.uncheck()
    assert _ticked(page) == []
    rows.nth(0).check()
    rows.nth(2).check()
    wanted = _ticked(page)
    page.click(TRIGGER)
    page.locator(f"{PANEL} [role=option]:not(:has(small))").first.click()
    sent: list[Any] = []

    def capture(route: Any) -> None:
        sent.append(json.loads(route.request.post_data))
        route.fulfill(status=200, content_type="application/json", body='{"ok":true,"changed":0}')

    page.route("**/movements/category", capture)
    with page.expect_navigation():
        apply.click()
    assert sent[0]["ids"] == wanted

    # a new filter empties it too
    page.locator("input[type=checkbox][name='ids[]']").first.check()
    page.select_option("#f-type", "contribution")
    with page.expect_response(lambda r: "type=contribution" in r.url):
        page.click(".filters button[type=submit]")
    wait_js(page, "() => !document.querySelector('.htmx-settling')")
    assert _ticked(page) == []
    watch.check()


def test_marking_the_selection_sends_the_mark(admin: Any, watch: Watch) -> None:
    page = admin
    page.goto("/movements")
    sent: list[Any] = []

    def capture(route: Any) -> None:
        raw = route.request.post_data
        sent.append(json.loads(raw) if raw.startswith("{") else parse_qs(raw))
        route.fulfill(status=200, content_type="application/json", body='{"ok":true,"changed":1}')

    page.route("**/movements/extraordinary", capture)
    for button, value in (("Marcar como extraordinarios", "yes"), ("Quitar la marca", None)):
        page.locator("input[type=checkbox][name='ids[]']").first.check()
        with page.expect_navigation():
            page.click(f"#bulk-form button:has-text('{button}')")
        assert len(sent[-1]["ids"]) == 1
        assert sent[-1].get("value") == value
        assert "category_id" not in sent[-1]
    watch.check()


def _money(text: str) -> Decimal:
    return Decimal(text.replace("\u00a0EUR", "").replace(".", "").replace(",", "."))


@pytest.mark.parametrize("query", ["", "?type=withdrawal", "?search=a&account_id=1"])
def test_the_total_is_the_sum_of_every_page(admin: Any, watch: Watch, query: str) -> None:
    page = admin
    page.goto("/movements" + query)
    shown: dict[str, list[Decimal]] = {}
    for line in page.locator(".movement-totals > li").all():
        parts = line.locator(".movement-totals-line > span .num").all_inner_texts()
        shown[line.locator("strong").first.inner_text()] = [_money(p) for p in parts[:3]]
    sums: dict[str, list[Decimal]] = {}
    while True:
        for row in page.locator("[data-edit-movement]").all():
            currency = row.get_attribute("data-currency")
            amount = Decimal(row.get_attribute("data-amount"))
            total = sums.setdefault(currency, [Decimal(0)] * 3)
            total[0 if amount > 0 else 1] += amount
            total[2] += amount
        nxt = page.locator("#movements-results nav.pagination a[rel=next]")
        if not nxt.count():
            break
        page.goto(nxt.get_attribute("href"))
    cents = Decimal("0.01")
    assert shown == {c: [v.quantize(cents) for v in values] for c, values in sums.items()}
    watch.check()


def test_the_first_subcategory_asks_and_the_rest_is_reassigned(
    admin: Any, server: Server, watch: Watch
) -> None:
    h = server.harness

    def post(path: str, body: dict[str, Any]) -> Any:
        r = h.call("admin", "POST", path, json_body=body)
        assert r.status_code in (200, 201), (path, r.text)
        return r.json()

    parent = post("/categories", {"name": "Cosas inventadas", "kind": "expense"})["id"]
    movement = post(
        "/movements",
        {"account_id": 1, "type": "withdrawal", "trade_date": "2026-01-10", "amount": "-12",
         "currency": "EUR", "description": "Compra inventada"},
    )["id"]  # fmt: skip
    post("/movements/category", {"ids": [movement], "category_id": parent})
    made = [parent]
    try:
        page = admin
        page.goto("/categories")
        page.click("[data-reveal-toggle][aria-controls=new-category-panel]")
        page.fill("#nc-name", "Parte inventada")
        page.select_option("#nc-parent", str(parent))
        page.click("#category-new button[type=submit]")
        dialog = page.locator("#first-child")
        assert "1 movimiento" in dialog.inner_text()
        labels = dialog.locator("button").all_inner_texts()
        assert labels[0] == "Pasarlos a «Parte inventada»"
        assert "Otros" in labels[1]
        assert page.evaluate("() => document.activeElement.value") == "later"
        with page.expect_navigation():
            page.keyboard.press("Enter")
        assert "1 movimiento" in page.inner_text("#reassign-notice")
        page.click("#reassign-notice a")
        page.wait_for_url("**/categories/reassign")
        page.goto(f"/categories/reassign?category_id={parent}")
        page.locator("input[type=checkbox][name='ids[]']").check()
        page.click("#reassign-category-picker")
        # opens inside the category the movements are in
        assert page.locator(f"{PANEL} .picker-option.back b").inner_text() == "Cosas inventadas"
        page.locator(f"{PANEL} [role=option]", has_text="Parte inventada").click()
        with page.expect_navigation():
            page.click("#reassign-bulk button[type=submit]")
        left = page.inner_text("main")
        assert "ya no queda nada por reasignar" in left or "No queda nada por reasignar" in left
        watch.check()
    finally:
        tree = h.call("admin", "GET", "/categories", headers=JSON).json()["categories"]
        made += [c["id"] for c in tree if c["parent_id"] == parent]
        post(f"/movements/{movement}/delete", {})
        for category in reversed(made):
            post(f"/categories/{category}/delete", {})


@pytest.mark.parametrize("answer", ["new", "other"])
def test_the_first_subcategory_can_take_what_there_was(
    admin: Any, server: Server, watch: Watch, answer: str
) -> None:
    h = server.harness

    def post(path: str, body: dict[str, Any]) -> Any:
        r = h.call("admin", "POST", path, json_body=body)
        assert r.status_code in (200, 201), (path, r.text)
        return r.json()

    def children() -> dict[str, int]:
        tree = h.call("admin", "GET", "/categories", headers=JSON).json()["categories"]
        return {c["name"]: c["id"] for c in tree if c["parent_id"] == parent}

    parent = post("/categories", {"name": "Trastos inventados", "kind": "expense"})["id"]
    movement = post(
        "/movements",
        {"account_id": 1, "type": "withdrawal", "trade_date": "2026-01-11", "amount": "-13",
         "currency": "EUR", "description": "Trasto inventado"},
    )["id"]  # fmt: skip
    post("/movements/category", {"ids": [movement], "category_id": parent})
    try:
        page = admin
        page.goto("/categories")
        page.click("[data-reveal-toggle][aria-controls=new-category-panel]")
        page.fill("#nc-name", "Pieza inventada")
        page.select_option("#nc-parent", str(parent))
        page.click("#category-new button[type=submit]")
        with page.expect_navigation():
            page.click(f"#first-child button[value={answer}]")
        rows = h.call("admin", "GET", "/movements?search=Trasto", headers=JSON).json()["items"]
        expected = "Pieza inventada" if answer == "new" else "Otros"
        assert [r["category_id"] for r in rows if r["id"] == movement] == [children()[expected]]
        # the button that adds «Otros» is there only while it is missing
        button = page.locator(f"form[action$='/categories/{parent}/other'] button")
        assert button.count() == (1 if answer == "new" else 0)
        if answer == "new":
            with page.expect_navigation():
                button.click()
            assert "Otros" in children()
        watch.check()
    finally:
        post(f"/movements/{movement}/delete", {})
        for category in [*children().values(), parent]:
            post(f"/categories/{category}/delete", {})


def test_a_note_is_written_from_its_row(admin: Any, server: Server, watch: Watch) -> None:
    page = admin
    page.goto("/movements")
    note = page.locator("#movements-results tbody .movement-note").first
    note.locator("summary").click()
    area = note.locator("textarea")
    area.fill("Observación inventada")
    with page.expect_navigation():
        note.locator("button[type=submit]").click()
    note = page.locator("#movements-results tbody .movement-note").first
    assert "has-note" in (note.get_attribute("class") or "")
    note.locator("summary").click()
    assert note.locator("textarea").input_value() == "Observación inventada"
    note.locator("textarea").fill("")
    with page.expect_navigation():
        note.locator("button[type=submit]").click()
    assert page.locator(".movement-note.has-note").count() == 0
    watch.check()


def _offered(page: Any) -> list[str]:
    page.wait_for_selector(f"{PANEL} [role=option]")
    return page.locator(f"{PANEL} [role=option] b").all_inner_texts()


def test_forecast_and_rules_use_the_picker(admin: Any, watch: Watch) -> None:
    page = admin
    page.goto("/forecast/items")
    page.click("[data-reveal-toggle][aria-controls=item-panel]")
    page.click("#item-form-category_id-picker")
    assert "Vivienda" in _offered(page)
    assert "Nómina" not in _offered(page)
    page.keyboard.press("Escape")
    page.select_option("#item-form-direction", "income")
    page.click("#item-form-category_id-picker")
    offered = _offered(page)
    assert "Nómina" in offered
    assert "Vivienda" not in offered
    page.keyboard.press("Escape")

    page.goto("/categories/rules")
    page.click("[data-reveal-toggle][aria-controls=rule-panel]")
    wait_js(page, "() => document.querySelectorAll('#rule-category option').length > 1")
    page.click("#rule-category-picker")
    _offered(page)
    page.keyboard.type("vehic")
    found = _offered(page)
    assert found
    page.keyboard.press("Enter")
    assert page.inner_text("#rule-category-picker") == found[0]
    page.click("[data-action=rule-reset]")
    assert page.inner_text("#rule-category-picker") == "Elige una categoría"
    watch.check()


def test_the_import_preview_uses_the_picker(admin: Any, server: Server, watch: Watch) -> None:
    page = admin
    page.goto(f"/import/{server.ids['preview_batch']}?rows_offset=0")
    select = page.locator(".category-override").first
    trigger = page.locator(".category-override + .picker-trigger").first
    wait_js(page, "() => document.querySelector('.category-override').options.length > 2")
    assert trigger.inner_text() == "Mantener la propuesta"
    trigger.click()
    offered = _offered(page)
    assert "Sin categoría" in offered
    assert "Mantener la propuesta" in offered
    page.locator(f"{PANEL} .picker-option.removes").click()
    assert select.input_value() == "none"
    assert trigger.inner_text() == "Sin categoría"
    watch.check()


def test_a_reader_sees_the_notes_and_nothing_to_edit_with(server: Server) -> None:
    harness = server.harness
    rows = harness.call("admin", "GET", "/movements", headers=JSON).json()["items"]
    note = {"note": "Nota inventada para lectura"}
    url = f"/movements/{rows[0]['id']}/note"
    assert harness.call("admin", "POST", url, json_body=note).is_success
    for path in ("/movements", "/movements/review", "/categories/reassign"):
        html = harness.call("viewer", "GET", path, headers={"Accept": "text/html"}).text
        assert "data-category-picker" not in html, path
        assert "category_picker.js" not in html, path
        assert 'name="ids[]"' not in html, path
        assert 'name="note"' not in html, path
    listing = harness.call("viewer", "GET", "/movements", headers={"Accept": "text/html"}).text
    assert note["note"] in listing


def test_what_an_item_replaces_follows_its_type(admin: Any, server: Server) -> None:
    """Only the expenses that repeat for an expense, and none is kept when the type changes."""
    page = admin
    page.goto("/forecast/items")
    page.click("[data-reveal-toggle][aria-controls=item-panel]")
    field = page.locator("#item-form-replaces")
    kinds = "els => els.filter(o => !o.disabled && o.dataset.kind).map(o => o.dataset.kind)"
    assert set(field.locator("option").evaluate_all(kinds)) == {"expense"}
    field.select_option(field.locator("option[data-kind=expense]").first.get_attribute("value"))
    if folder := os.environ.get("CAUDAL_SHOTS"):
        page.locator("#item-form").screenshot(path=f"{folder}/partida-sustituye.png")
    # chosen when editing, and removed again
    body = {
        "direction": "expense", "name": "Browser item", "amount": "12", "currency": "EUR",
        "first_due": "2030-01-01", "recurrence": "monthly",
    }  # fmt: skip
    made = server.harness.call("admin", "POST", "/forecast/items", json_body=body)
    assert made.status_code == 201, made.text
    page.reload()
    row = page.locator(f"#planned-{made.json()['id']} [data-item-edit]")
    for choose in (True, False):
        row.click()
        monthly = "els => els.filter(o => !o.disabled && /Mensual/.test(o.text)).map(o => o.value)"
        value = field.locator("option[data-kind]").evaluate_all(monthly)[0] if choose else ""
        field.select_option(value)
        with page.expect_navigation():
            page.click("#item-form button[type=submit]")
        row.click()
        assert field.input_value() == value
    page.click("#item-panel [data-reveal-close]")
    page.click("[data-reveal-toggle][aria-controls=item-panel]")
    field.select_option(field.locator("option[data-kind=expense]").first.get_attribute("value"))
    page.select_option("#item-form-direction", "income")
    assert field.input_value() == ""
    assert set(field.locator("option").evaluate_all(kinds)) == {"income"}
