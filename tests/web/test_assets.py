"""Static rules over the shipped frontend files: vendored hashes, no inline code or styles, no
browser storage, no dynamic evaluation (SPEC 10, THREAT_MODEL 6.2)."""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[2] / "app" / "web"
STATIC = WEB / "static"
TEMPLATES = WEB / "templates"
VENDORED = {
    "htmx.min.js": "htmx.org",
    "alpine-csp.min.js": "@alpinejs/csp",
    "chart.umd.js": "chart.js",
}


def _sha384(path: Path) -> str:
    return base64.b64encode(hashlib.sha384(path.read_bytes()).digest()).decode()


@pytest.mark.parametrize("name", sorted(VENDORED))
def test_vendored_file_hash_matches_the_record_and_the_script_tag(name: str) -> None:
    digest = _sha384(STATIC / "vendor" / name)
    record = (STATIC / "vendor" / "VENDOR.md").read_text()
    assert digest in record, name
    assert VENDORED[name] in record
    base = (TEMPLATES / "base.html").read_text()
    assert f'static/vendor/{name}" nonce="{{{{ nonce }}}}" integrity="sha384-{digest}"' in base


def test_no_cdn_and_no_external_url_in_the_frontend() -> None:
    for path in [
        *TEMPLATES.rglob("*.html"),
        *(STATIC / "js").glob("*.js"),
        STATIC / "css/caudal.css",
    ]:
        text = path.read_text()
        assert not re.search(r"(?:src|href)=\"(?:https?:)?//", text), path
        assert not re.search(r"url\(\s*['\"]?https?:", text), path
        if path.suffix == ".js":
            assert "http://" not in text and "https://" not in text, path


FORBIDDEN_JS = (
    "eval(",
    "new Function",
    "innerHTML",
    "outerHTML",
    "insertAdjacentHTML",
    "document.write",
    "localStorage",
    "sessionStorage",
    "document.cookie",
    'setTimeout("',
    "x-html",
)


@pytest.mark.parametrize("path", sorted((STATIC / "js").glob("*.js")), ids=lambda p: p.name)
def test_own_scripts_have_no_dangerous_apis(path: Path) -> None:
    text = re.sub(r"/\*.*?\*/", "", path.read_text(), flags=re.S)
    text = re.sub(r"(?m)^\s*//.*$", "", text)
    for token in FORBIDDEN_JS:
        assert token not in text, (path.name, token)


def test_templates_have_no_inline_style_script_or_handlers() -> None:
    for path in TEMPLATES.rglob("*.html"):
        text = re.sub(r"\{#.*?#\}", "", path.read_text(), flags=re.S)  # Jinja comments
        assert not re.search(r"\sstyle\s*=", text), path
        assert "<style" not in text, path
        assert "x-html" not in text and "hx-on" not in text, path
        assert not re.search(r"\son[a-z]+\s*=", text), path
        assert "|safe" not in text.replace(" ", "") and "| safe" not in text, path
        assert "js:" not in text, path
        for tag in re.findall(r"<script\b[^>]*>", text):
            assert 'nonce="{{ nonce }}"' in tag, (path, tag)
            assert "src=" in tag or "application/json" in tag, (path, tag)
        for tag in re.findall(r"<link\b[^>]*stylesheet[^>]*>", text):
            assert 'nonce="{{ nonce }}"' in tag, (path, tag)


def test_stylesheet_has_no_remote_or_inline_data() -> None:
    css = (STATIC / "css" / "caudal.css").read_text()
    assert "@import" not in css and "data:" not in css
