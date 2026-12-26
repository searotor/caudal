"""Static rules of SPEC 10 on the templates and scripts of the data screens."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "app" / "web"
DIRS = (
    "imports", "profiles", "catalog", "reconciliation", "cashflow", "categories", "prices",
    "first_steps", "reports", "forecast",
)  # fmt: skip
TEMPLATES = sorted(
    [p for d in DIRS for p in (ROOT / "templates" / d).glob("*.html")]
    + [ROOT / "templates" / "_page_i18n.html"]
)
SCRIPTS = sorted(
    ROOT / "static" / "js" / f"{n}.js"
    for n in (
        "page", "imports", "profiles", "catalog", "reconciliation", "cashflow", "categories",
        "prices", "reports", "forecast",
    )
)  # fmt: skip


def test_the_folders_hold_templates() -> None:
    assert len(TEMPLATES) >= 20


@pytest.mark.parametrize("path", TEMPLATES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_template_hygiene(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"""\sstyle\s*=""", text), "style attribute"
    assert "<style" not in text
    assert "x-html" not in text
    assert not re.search(r"\shx-on", text)
    assert not re.search(r"""\son[a-z]+\s*=""", text), "inline event handler"
    assert "javascript:" not in text and "js:" not in text
    assert "localStorage" not in text and "sessionStorage" not in text
    assert "| safe" not in text and "|safe" not in text, "safe filter"
    assert "{% autoescape false" not in text
    for tag in re.findall(r"<script\b[^>]*>", text):
        assert "nonce=" in tag, tag
        assert "src=" in tag or "application/json" in tag, tag
    for tag in re.findall(r"<link\b[^>]*>", text):
        assert "nonce=" in tag, tag
    # every link and action carries the base path (or is a fragment)
    for href in re.findall(r"""(?<![\w-])(?:href|action)="([^"]*)\"""", text):
        assert href.startswith(("{{ base_path }}", "#", "{{ ")), href
    assert "http://" not in text and "https://" not in text


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: p.name)
def test_script_hygiene(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    for banned in ("localStorage", "sessionStorage", "innerHTML", "outerHTML", "insertAdjacentHTML",
                   "document.write", "eval(", "new Function", "setTimeout(\"", "x-html"):  # fmt: skip
        assert banned not in text, banned
    assert "document.cookie" not in text
    assert "http://" not in text and "https://" not in text
