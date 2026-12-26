"""Every warning is documented: chapter 24 of the user manual, in both languages, has each warning
code (``W_``) and each line of the «Pending» box of the Summary, with the text of the screen."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from babel.messages.pofile import read_po

ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "app" / "web" / "templates"

# The screens show these with a text of their own and without the code; the chapter has that text.
OWN_TEXT = {
    "W_ASSET_DEBT_OVER_VALUE",
    "W_LOAN_REVIEW_MISSING",
    "W_LOAN_REVIEW_SOON",
}


def chapter(lang: str) -> str:
    return (ROOT / "docs" / "user" / lang / "24-warnings.md").read_text(encoding="utf-8")


def plurals(lang: str) -> dict[str, str]:
    """{singular msgid: the plural of the screen}"""
    path = ROOT / "app" / "i18n" / "locale" / lang / "LC_MESSAGES" / "messages.po"
    with path.open("rb") as handle:
        return {m.id[0]: m.string[1] for m in read_po(handle) if isinstance(m.id, tuple | list)}


@pytest.mark.parametrize("lang", ["es", "en"])
def test_every_warning_code_is_documented(lang: str) -> None:
    texts = (TEMPLATES / "_error_texts.html").read_text(encoding="utf-8")
    codes = set(re.findall(r'"(W_[A-Z0-9_]+)"', texts))
    assert len(codes) > 5
    assert not {c for c in codes - OWN_TEXT if c not in chapter(lang)}


@pytest.mark.parametrize("lang", ["es", "en"])
def test_every_line_of_the_pending_box_is_documented(lang: str) -> None:
    summary = (TEMPLATES / "summary.html").read_text(encoding="utf-8")
    lines = re.findall(r'tray\.append\(\(ngettext\("([^"]+)"', summary)
    assert len(lines) >= 6
    shown = {plurals(lang)[line].replace("%(n)s", "N").replace("%(year)s", "…") for line in lines}
    assert not {text for text in shown if text not in chapter(lang)}
