"""The "File" tab of the import preview (SPEC 6.7, 10.2), rendered with invented data shaped as
SPEC 9: configuration block, tabs, unavailable reasons, history counts and the "edited" label."""

from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import Any

import pytest

from app.api.render import make_environment
from app.i18n import translations
from tests.web.pagecheck import check_page

REPO = Path(__file__).resolve().parents[2]
BASE = "/ingress"
HOSTILE = "</script><script>alert(1)</script>"


class _Response:
    status_code = 200

    def __init__(self, text: str) -> None:
        self.text = text
        self.headers = {"content-security-policy": "script-src 'nonce-n'"}


def _render(template: str, data: dict[str, Any], locale: str = "en") -> str:
    tr = translations(locale)
    url = type("U", (), {"path": "/import/5"})()
    request = type("R", (), {"url": url, "query_params": {}})()
    return (
        make_environment()
        .get_template(template)
        .render(
            data=data,
            request=request,
            nonce="n",
            csrf_token="t",
            locale=locale,
            version="0",
            mode="standalone",
            base_path=BASE,
            user={"display_name": "A", "role": "admin"},
            is_admin=True,
            is_viewer=True,
            gettext=tr.gettext,
            ngettext=tr.ngettext,
            _=tr.gettext,
        )
    )


def _preview(**extra: Any) -> dict[str, Any]:
    ref = {"sheet": 1, "row": 4}
    return {
        "counts": {"ok": 2, "duplicate": 0, "skipped": 0, "ignored": 0, "error": 1},
        "price_counts": None,
        "flagged_prices": 0,
        "needs_dedupe_ack": False,
        "dedupe_ratio": "0",
        "openings_movable": 0,
        "totals": {},
        "type_mapping": [],
        "unknown_type_texts": [],
        "issues": [{"ref": ref, "code": "E_NUMBER", "field": "amount", "severity": "error"}],
        "issues_omitted": 0,
        "unresolved_accounts": [],
        "unresolved_instruments": [],
        "transfer_proposals": [],
        "ambiguous_transfers": [],
        "reconciliation": None,
        "categorizable": 0,
        "file_sha256": "0" * 64,
        "can_commit": False,
        "profile_id": 3,
        "grid_version": 2,
        **extra,
    }


def _data(**extra: Any) -> dict[str, Any]:
    return {
        "batch_id": 5,
        "kind": "cash",
        "source": "profile",
        "status": "preview",
        "preview": _preview(),
        **extra,
    }


def _grid(**extra: Any) -> dict[str, Any]:
    return {
        "field_columns": {"1": {"date": [1]}},
        "version": 2,
        "profile_id": 3,
        "sheets": [{"index": 1, "name": HOSTILE, "rows": 6, "columns": 3}],
        **extra,
    }


def _config(text: str) -> dict[str, Any]:
    block = re.search(r'class="grid-config" nonce="n">(.*?)</script>', text, re.S)
    assert block
    return dict(json.loads(block.group(1)))


@pytest.mark.parametrize("locale", ["es", "en"])
def test_file_tab_page(locale: str) -> None:
    text = _render("imports/batch.html", _data(grid=_grid()), locale)
    check_page(_Response(text))
    config = _config(text)
    assert config["batch_id"] == 5 and config["version"] == 2
    assert config["field_columns"] == {"1": {"date": [1]}}
    assert config["sheets"][0]["name"] == HOSTILE  # escaped inside the block, intact as data
    assert "<script>alert" not in text
    assert config["errors"]["E_GRID_STALE"] and config["fields"]["amount"]
    assert 'role="grid"' in text and "/static/js/import_grid.js" in text
    assert f'href="{BASE}/import/5/grid" data-tab="file" aria-current="page"' in text
    assert re.search(r'<div id="import-summary"[^>]* hidden', text)
    assert 'hx-trigger="caudal:preview-changed from:body"' in text
    assert 'data-grid-version="2"' in text
    # every button says what it does, and the shortcuts are declared
    for name in ("undo", "redo", "apply", "next-problem", "previous-problem"):
        assert re.search(rf'data-grid="{name}" aria-keyshortcuts="[^"]+"', text), name
    title = "Buscar y reemplazar" if locale == "es" else "Find and replace"
    assert title in html.unescape(text)


def test_summary_tab_links_errors_to_their_rows() -> None:
    text = _render("imports/batch.html", _data())
    check_page(_Response(text))
    assert re.search(r'data-tab="summary" aria-current="page"', text)
    assert 'data-goto-sheet="1" data-goto-row="4"' in text
    assert f'href="{BASE}/import/5/grid#r-1-4"' in text
    assert "row 4" in text  # the file row number, as the grid shows it
    assert "grid-config" not in text  # loaded when the tab is opened
    other = _render("imports/batch.html", _data(source="portfolio_performance"))
    assert "data-tab=" not in other and "data-goto-row" not in other


def test_fragment_is_only_the_tab_and_says_why_it_cannot_be_edited() -> None:
    fragment = _render("imports/_grid.html", _data(grid=_grid()))
    assert "<html" not in fragment and 'x-data="importGrid"' in fragment
    for reason in ("W_GRID_UNAVAILABLE", "E_GRID_NOT_EDITABLE"):
        closed = _render("imports/_grid.html", _data(grid={"reason": reason}))
        assert reason in closed
        assert "grid-config" not in closed and 'role="grid"' not in closed


def test_history_and_result_show_edit_counts_without_values() -> None:
    counts = {"edited": 3, "inserted": 1, "deleted": 2, "requests": 4, "fixed": {}}
    batch = {
        "id": 5,
        "kind": "cash",
        "source": "profile",
        "status": "committed",
        "created_at": "2026-01-02T10:00:00",
        "file_size": 10,
        "edit_counts": counts,
    }
    listing = _render("imports/index.html", {"batches": [batch], "profiles": []})
    check_page(_Response(listing))
    wanted = "Edited rows: 3. Inserted: 1. Deleted: 2."
    assert wanted in listing
    result = _render(
        "imports/batch.html",
        {"batch_id": 5, "kind": "cash", "source": "profile", "status": "committed",
         "edit_counts": counts},
    )  # fmt: skip
    assert wanted in result


@pytest.mark.parametrize("edited", [True, False])
def test_movement_list_labels_edited_rows(edited: bool) -> None:
    source = (REPO / "app/web/templates/movements/_results.html").read_text(encoding="utf-8")
    line = next(x for x in source.splitlines() if "edited_row" in x)
    closing = "</span></span>{% endif %}"
    part = line[line.index("{% if r.edited_row") : line.index(closing) + len(closing)]
    env = make_environment()
    tr = translations("es")
    out = env.from_string('{% import "_macros.html" as ui with context %}' + part).render(
        r={"edited_row": edited, "import_batch_id": 7}, _=tr.gettext, gettext=tr.gettext,
        ngettext=tr.ngettext, locale="es", base_path="", mode="standalone",
    )  # fmt: skip
    assert ("Editada" in out) is edited
    assert ("importación 7" in out) is edited


def test_new_files_have_no_inline_code_or_html_sinks() -> None:
    template = (REPO / "app/web/templates/imports/_grid.html").read_text(encoding="utf-8")
    for bad in ("style=", "x-html", "hx-on", "onclick="):
        assert bad not in template
    script = (REPO / "app/web/static/js/import_grid.js").read_text(encoding="utf-8")
    for bad in ("innerHTML =", "outerHTML =", "insertAdjacentHTML", "eval(", "new Function",
                "localStorage", "sessionStorage", ".style."):  # fmt: skip
        assert bad not in script
