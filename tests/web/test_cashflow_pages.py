"""Income and expenses, month detail, savings and net worth (criterion 9-9a: the simulation text
is always shown, in Spanish and in English) and the categories and rules screens."""

from __future__ import annotations

from typing import Any

import pytest
from markupsafe import escape

from app.auth.modes import Mode
from app.cashflow.service import SIMULATION_TEXT
from tests.api.conftest import Harness
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures
from tests.web.datafix import JSON, demo, get_html, set_locale  # noqa: F401 - fixtures
from tests.web.pagecheck import check_page, links


def _base(h: Harness) -> str:
    return "/api/hassio_ingress/abcDEF123" if h.mode is Mode.INGRESS else ""


def _prefixed(h: Harness, page: Any) -> None:
    for href in links(page):
        assert href.startswith("#") or href.startswith(_base(h) + "/"), href


@pytest.mark.parametrize("who", ["admin", "viewer"])
def test_cashflow_pages_render(demo: Harness, who: str) -> None:  # noqa: F811
    for path in ("/cashflow", "/cashflow/2025-06", "/cashflow/projection"):
        r = get_html(demo, who, path)
        page = check_page(r)
        _prefixed(demo, page)
    index = get_html(demo, who, "/cashflow")
    assert 'id="cashflow-chart"' in index.text and 'id="cashflow-table"' in index.text
    assert 'for="cf-account"' in index.text and 'for="cf-month"' in index.text
    month = get_html(demo, who, "/cashflow/2025-06")
    assert 'id="month-data"' in month.text and 'id="category-table"' in month.text
    assert "/cashflow/2025-05" in month.text and "/cashflow/2025-07" in month.text
    assert get_html(demo, "guest", "/cashflow").status_code == 403


def test_cashflow_month_rejects_a_bad_month_without_a_page(demo: Harness) -> None:  # noqa: F811
    r = get_html(demo, "admin", "/cashflow/2025-13")
    assert r.status_code == 400


def test_savings_page_always_shows_the_simulation_text_in_both_languages(
    demo: Harness,  # noqa: F811
) -> None:
    try:
        for locale in ("es", "en"):
            set_locale(demo, locale)
            for who in ("admin", "viewer"):
                r = get_html(demo, who, "/cashflow/projection")
                check_page(r)
                assert str(escape(SIMULATION_TEXT[locale])) in r.text, (locale, who)
                assert 'id="simulation-text"' in r.text
                # the fixed text sits in the same card as the projection chart
                text_at = r.text.index('id="simulation-text"')
                assert text_at < r.text.index('id="projection-chart"')
                assert 'id="bridge-chart"' in r.text and 'name="s_window"' in r.text
            custom = get_html(demo, "viewer", "/cashflow/projection?r=5.5&s_window=3&months=24")
            check_page(custom)
            assert str(escape(SIMULATION_TEXT[locale])) in custom.text
            assert 'value="5.5' in custom.text and 'value="24"' in custom.text
    finally:
        set_locale(demo, "es")


def test_categories_and_rules_pages(demo: Harness) -> None:  # noqa: F811
    tree = get_html(demo, "admin", "/categories")
    page = check_page(tree)
    _prefixed(demo, page)
    assert 'data-action="archive-category"' in tree.text and 'id="category-new"' in tree.text
    assert 'id="nc-name"' in tree.text
    viewer_tree = get_html(demo, "viewer", "/categories")
    check_page(viewer_tree)
    assert 'data-action="archive-category"' not in viewer_tree.text  # read-only for viewers
    rules = get_html(demo, "admin", "/categories/rules")
    check_page(rules)
    assert 'id="bulk-card"' in rules.text and 'id="rule-form"' in rules.text
    assert 'data-action="rule-test"' in rules.text and 'id="bulk-status"' in rules.text
    viewer_rules = get_html(demo, "viewer", "/categories/rules")
    check_page(viewer_rules)
    assert 'id="bulk-card"' not in viewer_rules.text


def test_rules_page_lists_rules_in_order_with_the_text_escaped(demo: Harness) -> None:  # noqa: F811
    for value in ("<b>zzz</b>", "alquiler"):
        r = demo.call(
            "admin", "POST", "/categories/rules", headers=JSON,
            json_body={"field": "description", "op": "contains", "value": value, "category_id": 8},
        )  # fmt: skip
        assert r.status_code == 201, r.text
    page = get_html(demo, "admin", "/categories/rules")
    check_page(page)
    assert "<b>zzz</b>" not in page.text
    assert page.text.index("&lt;b&gt;zzz") < page.text.index(">alquiler<")
    assert page.text.count('data-action="rule-up"') >= 2
