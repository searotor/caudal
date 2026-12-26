"""Settings pages: selects, help buttons, defaults, collapsible menu and the save confirmation."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from app.auth.modes import Mode
from tests.api.conftest import Harness, build_harness
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures

HTML = {"Accept": "text/html"}
STATIC = Path(__file__).resolve().parents[2] / "app" / "web" / "static"


@pytest.fixture(scope="module")
def demo(baseline: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Harness]:  # noqa: F811
    h = build_harness(
        tmp_path_factory.mktemp("web-settings") / "data",
        Mode.INGRESS,
        db_source=baseline.root / "caudal.db",
    )
    yield h
    h.services.engine.dispose()


def _page(h: Harness, path: str = "/settings") -> str:
    r = h.call("admin", "GET", path, headers=HTML)
    assert r.status_code == 200, r.text
    return r.text


def test_currency_and_timezone_are_selects_with_valid_zones(demo: Harness) -> None:
    html = _page(demo)
    assert re.search(r'<select id="f-base_currency" name="base_currency"', html)
    assert re.search(r'<select id="f-timezone" name="timezone"', html)
    assert '<optgroup label="Europe">' in html
    zones = re.findall(r'<option value="([A-Za-z_]+/[A-Za-z_/+-]+)"', html)
    assert "Europe/Madrid" in zones
    for zone in zones:
        ZoneInfo(zone)
    assert '<input type="text" id="f-timezone"' not in html


def test_every_setting_field_has_a_help_button_and_text(demo: Harness) -> None:
    for path in ("/settings", "/settings/providers"):
        html = _page(demo, path)
        buttons = re.findall(r'<button type="button" class="help-btn"[^>]*>', html)
        assert buttons
        for tag in buttons:
            assert 'aria-expanded="false"' in tag and re.search(r'aria-label="(Help|Ayuda): ', tag)
            target = re.search(r'aria-controls="([^"]+)"', tag)
            assert target is not None
            assert re.search(rf'<p class="help help-tip" id="{target.group(1)}" hidden>', html)
    html = _page(demo)
    for name in (
        "base_currency",
        "timezone",
        "tolerance_units",
        "tolerance_cash",
        "tolerance_value",
    ):
        assert f'id="f-{name}-tip"' in html
    assert re.search(r"(Default|Por defecto): 0\.001", html)
    assert re.search(r"(Default|Por defecto): 1\.00", html)


def test_help_toggle_script_is_delegated_and_menu_groups_are_buttons(demo: Harness) -> None:
    js = (STATIC / "js" / "app.js").read_text()
    assert "data-help-toggle" in js and 'Alpine.data("navGroup"' in js
    html = _page(demo)
    groups = re.findall(r'<button type="button" class="nav-group-btn"[^>]*>', html)
    assert len(groups) >= 3
    for tag in groups:
        assert "aria-expanded=" in tag and "aria-controls=" in tag
    # The group of the current page starts open, the others closed.
    assert re.search(r'data-open="true"', html) and re.search(r'<ul id="nav-\w+" hidden', html)
    assert re.search(r'<ul id="nav-admin" :hidden', html)


def test_settings_forms_confirm_saving_with_a_status_region(demo: Harness) -> None:
    html = _page(demo)
    forms = re.findall(r'<form[^>]*id="settings-[a-z]+"[^>]*>', html)
    assert forms and all('data-redirect="none"' in f for f in forms)
    statuses = re.findall(r'<p class="form-status" role="status" aria-live="polite"[^>]*>', html)
    assert len(statuses) == len(forms)
    assert all(
        re.search(r'data-saved-text="(Settings saved|Ajustes guardados)"', s) for s in statuses
    )
    assert 'class="form-error alert alert-error" role="alert"' in html
    js = (STATIC / "js" / "app.js").read_text()
    assert "showSaved" in js and "form-status" in js


def test_default_country_is_a_localized_select(demo: Harness) -> None:
    html = _page(demo)
    assert re.search(r'<select id="f-default_country" name="default_country"', html)
    assert '<option value="ES">' in html and 'id="f-default_country-tip"' in html
    assert '<option value="">' in html


def test_new_institution_form_prefills_the_default_country() -> None:
    from app.api.render import make_environment
    from app.i18n import translations

    tr = translations("en")

    def render(data: dict[str, Any]) -> str:
        return (
            make_environment()
            .get_template("masters/institutions.html")
            .render(
                request=type("R", (), {"url": type("U", (), {"path": "/institutions"})(), "query_params": {}})(),
                nonce="n", csrf_token="t", locale="en", version="0", mode="standalone",
                base_path="", user={"display_name": "A", "role": "admin"},
                is_admin=True, is_viewer=True, data=data,
                gettext=tr.gettext, ngettext=tr.ngettext, _=tr.gettext,
            )
        )  # fmt: skip

    assert re.search(
        r'name="country" value="PT"', render({"institutions": [], "default_country": "PT"})
    )
    assert 'name="country" value=' not in render({"institutions": []})


def test_account_holders_wrap_inside_their_box() -> None:
    css = (STATIC / "css" / "caudal.css").read_text()
    assert ".holder-list li { overflow-wrap: anywhere; }" in css
    html = (STATIC.parent / "templates" / "accounts" / "detail.html").read_text()
    assert 'class="holder-list"' in html and '<span class="nowrap">{{ hmap' not in html


def test_profile_wizard_explains_every_target_field() -> None:
    root = STATIC.parent
    html = (root / "templates" / "profiles" / "wizard.html").read_text()
    options = re.search(r'id="tpl-wiz-field">(.*?)</template>', html, re.S)
    assert options is not None
    fields = re.findall(r'\[("date".*?"balance")\]', options.group(1), re.S)[0]
    names = re.findall(r'"([a-z_]+)"', fields)
    help_block = re.search(r'id="tpl-wiz-fieldhelp">(.*?)</template>', html, re.S)
    assert help_block is not None
    for name in [*names, "_none", "_label"]:
        assert f'data-k="{name}"' in help_block.group(1), name
    js = (root / "static" / "js" / "profiles.js").read_text()
    assert "data-help-toggle" in js and "help-btn" in js


def test_profile_wizard_asks_for_the_row_order() -> None:
    root = STATIC.parent
    html = (root / "templates" / "profiles" / "wizard.html").read_text()
    assert 'id="wiz-order"' in html
    for value in ("unknown", "ascending", "descending"):
        assert f'("{value}", _(' in html
    js = (root / "static" / "js" / "profiles.js").read_text()
    assert 'profile.table.order = $("wiz-order").value' in js
    from app.imports.profile import TableSpec

    assert TableSpec.model_fields["order"].default == "unknown"
    assert TableSpec(header="none", order="descending").order == "descending"


def test_wizard_offers_the_opening_balance_of_cash_profiles() -> None:
    root = STATIC.parent
    html = (root / "templates" / "profiles" / "wizard.html").read_text()
    assert 'id="wiz-opening"' in html and 'id="wiz-cash-options"' in html
    js = (root / "static" / "js" / "profiles.js").read_text()
    assert 'opening_balance: "from_first_row"' in js and 'profile.table.order !== "unknown"' in js
    from app.imports.profile import CashOptions

    assert CashOptions(opening_balance="from_first_row").opening_balance == "from_first_row"


def test_import_preview_names_accounts_and_explains_differences() -> None:
    root = STATIC.parent
    batch = (root / "templates" / "imports" / "batch.html").read_text()
    assert (
        'data-account-id="{{ b.account_id }}"' in batch
        and 'data-account-id="{{ r.account_id }}"' in batch
    )
    assert "Account #%(a)s" not in batch
    assert "differs_help()" in batch
    detail = (root / "templates" / "reconciliation" / "detail.html").read_text()
    assert "{% if not rep.ok %}" in detail and "Use as the opening position" in detail
    assert "nameAccounts" in (root / "static" / "js" / "imports.js").read_text()
    # The buttons the explanation names exist with that exact label.
    recon = (root / "templates" / "reconciliation" / "detail.html").read_text()
    assert "Settle with an adjustment" in recon and "Settle with an adjustment" in batch


def test_import_issues_are_grouped_and_ordered_errors_first() -> None:
    from app.api.render import make_environment
    from app.i18n import translations

    source = (STATIC.parent / "templates" / "imports" / "batch.html").read_text()
    start = source.index("{% set ns = namespace(groups={}, order=[]) %}")
    end = source.index("{% if pv.issues_omitted %}")
    header = (
        '{% import "_macros.html" as ui with context %}'
        '{% from "_error_texts.html" import ERROR_TEXTS, FIELD_LABELS with context %}'
    )
    tr = translations("en")
    env = make_environment()

    def ref(sheet: int, row: int) -> Any:
        return type("Ref", (), {"sheet": sheet, "row": row})()

    def issue(code: str, field: str | None, sev: str, row: int, sheet: int = 1) -> Any:
        return type(
            "I", (), {"code": code, "field": field, "severity": sev, "ref": ref(sheet, row)}
        )()

    issues = [issue("W_TEXT_TRUNCATED", "description", "warning", r) for r in (463, 464, 465, 834)]
    issues += [issue("W_DEDUPE_HIGH", None, "warning", 0, 0), issue("E_DATE", "date", "error", 7)]
    html = env.from_string(header + source[start:end] + "{% endcall %}").render(
        pv={"issues": issues}, locale="en", base_path="", mode="standalone",
        gettext=tr.gettext, ngettext=tr.ngettext, _=tr.gettext,
    )  # fmt: skip
    assert html.index("E_DATE") < html.index("W_TEXT_TRUNCATED")  # errors first
    assert html.count("W_TEXT_TRUNCATED") == 1  # one line for the four rows
    assert "4 rows." in html and "Description" in html
    assert "Sheet 1, rows 463-465, 834" in html
    assert "Whole file" in html and "W_DEDUPE_HIGH" in html


def test_create_forms_open_from_a_new_button() -> None:
    root = STATIC.parent / "templates"
    expected = {
        "accounts/list.html": "new-account-panel",
        "masters/institutions.html": "new-institution-panel",
        "masters/holders.html": "new-holder-panel",
        "instruments/list.html": "new-instrument-panel",
        "users/list.html": "new-user-panel",
        "categories/index.html": "new-category-panel",
        "forecast/items.html": "item-panel",
        "categories/rules.html": "rule-panel",
        "movements/list.html": "movement-panel",
    }
    for name, panel in expected.items():
        text = (root / name).read_text()
        assert f'ui.reveal_panel("{panel}"' in text, name
        assert f'ui.reveal_button("{panel}"' in text, name
    macros = (root / "_macros.html").read_text()
    assert (
        "data-reveal-toggle" in macros
        and "aria-controls" in macros
        and "data-reveal-close" in macros
    )
    js = (STATIC / "js" / "app.js").read_text()
    assert "data-reveal-toggle" in js and "window.caudal.reveal(form)" in js


def test_new_button_markup_is_accessible(demo: Harness) -> None:
    html = _page(demo, "/institutions")
    assert re.search(
        r'<button type="button" class="btn btn-primary" data-reveal-toggle aria-expanded="false"'
        r' aria-controls="new-institution-panel">',
        html,
    )
    assert re.search(r'<div id="new-institution-panel" data-reveal-panel hidden>', html)
    assert "data-reveal-close" in html
