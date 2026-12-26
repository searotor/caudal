"""Structural checks every rendered page must pass (SPEC 10, THREAT_MODEL 6.2).

``check_page(response)`` parses the HTML of a response and asserts: no ``style=`` attribute, no
``x-html``, no ``hx-on*`` attribute, no ``js:`` in ``hx-vals``/``hx-headers``, no inline script
(only ``type=application/json`` data blocks), the nonce of the CSP on every script and stylesheet
and on every JSON data block, no external resource, and the CSRF token in every POST form.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser
from typing import Any

from app.api.config import SOURCE_URL

NONCE_RE = re.compile(r"'nonce-([^']+)'")


class _Page(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags: list[tuple[str, dict[str, str | None]]] = []
        self.forms: list[dict[str, Any]] = []
        self._form: dict[str, Any] | None = None
        self._script: dict[str, Any] | None = None
        self.inline_scripts: list[str] = []
        self.title = ""
        self._in_title = False
        self.h1_count = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        self.tags.append((tag, a))
        if tag == "form":
            self._form = {"attrs": a, "csrf": False}
            self.forms.append(self._form)
        elif tag == "input" and self._form is not None and a.get("name") == "csrf_token":
            self._form["csrf"] = bool(a.get("value"))
        elif tag == "script":
            self._script = {"attrs": a, "text": ""}
        elif tag == "title":
            self._in_title = True
        elif tag == "h1":
            self.h1_count += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "form":
            self._form = None
        elif tag == "script" and self._script is not None:
            if "src" not in self._script["attrs"]:
                self.inline_scripts.append(self._script["attrs"].get("type") or "")
            self._script = None
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        if self._script is not None:
            self._script["text"] += data
        if self._in_title:
            self.title += data


def parse(html: str) -> _Page:
    page = _Page()
    page.feed(html)
    return page


def check_page(response: Any, *, expect_csrf_body: bool = True) -> _Page:
    assert response.status_code == 200, (response.status_code, response.text[:200])
    html = response.text
    csp = response.headers["content-security-policy"]
    found = NONCE_RE.search(csp)
    assert found, csp
    nonce = found.group(1)
    page = parse(html)
    for tag, attrs in page.tags:
        names = set(attrs)
        assert "style" not in names, (tag, attrs)
        assert "x-html" not in names, (tag, attrs)
        assert not any(n.startswith("hx-on") or n.startswith("on") for n in names), (tag, attrs)
        assert "srcdoc" not in names
        for key in ("hx-vals", "hx-headers"):
            assert "js:" not in (attrs.get(key) or ""), (tag, attrs)
        if tag == "script":
            if "src" in attrs:
                assert attrs.get("nonce") == nonce, attrs
                assert (attrs["src"] or "").startswith("/") or "/static/" in (attrs["src"] or "")
            elif attrs.get("type") == "application/json":
                assert attrs.get("nonce") == nonce, attrs
            else:
                raise AssertionError(f"inline script: {attrs}")
        if tag == "link" and (attrs.get("rel") or "") == "stylesheet":
            assert attrs.get("nonce") == nonce, attrs
        for key in ("src", "href", "action"):
            value = attrs.get(key) or ""
            if tag == "a" and key == "href" and value == SOURCE_URL:
                # The only external link: where the source is offered (AGPL-3.0 section 13).
                assert "noopener" in (attrs.get("rel") or ""), attrs
                continue
            assert not value.startswith(("http://", "https://", "//")), (tag, attrs)
        assert tag != "style", "inline <style>"
    for form in page.forms:
        if (form["attrs"].get("method") or "get").lower() == "post":
            assert form["csrf"], form["attrs"]
    if expect_csrf_body:
        body = [a for t, a in page.tags if t == "body"]
        assert body and "X-CSRF-Token" in (body[0].get("hx-headers") or "")
    assert "x-html" not in html and "localStorage" not in html and "sessionStorage" not in html
    return page


def links(page: _Page) -> list[str]:
    """The page's own links: the source-code link of the menu (checked in `check_page`) is left out."""
    hrefs = [a["href"] or "" for t, a in page.tags if t == "a" and "href" in a]
    return [h for h in hrefs if h != SOURCE_URL]
