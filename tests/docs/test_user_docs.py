"""Checks on the user manual in docs/user: mirrored languages, links and error codes."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
USER_DOCS = ROOT / "docs" / "user"
LANGS = ("es", "en")
ROOT_DOCS = tuple(
    ROOT / name for name in ("README.md", "README.en.md", "README.es.md", "CONTRIBUTING.md")
)
ERROR_TEMPLATE = ROOT / "app" / "web" / "templates" / "_error_texts.html"
TROUBLESHOOTING = "16-troubleshooting.md"

HEADING = re.compile(r"^#{1,6} \S")
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
ERROR_KEY = re.compile(r'"(E_[A-Z0-9_]+)": _\(')
# Startup and backup-tool sources: every closed code they quote must be in the startup table.
STARTUP_SOURCES = (
    *sorted((ROOT / "app" / "db").glob("*.py")),
    ROOT / "app" / "api" / "config.py",
    ROOT / "app" / "auth" / "tls.py",
    ROOT / "app" / "__main__.py",
    ROOT / "app" / "cli.py",
    ROOT / "docker" / "dbtool.py",
)
QUOTED_CODE = re.compile(r"[\"']([EWI]_[A-Z][A-Z0-9_]+)[\"']")
STARTUP_HEADING = {"en": "## Startup codes", "es": "## Códigos de arranque"}
NEXT_SECTION = re.compile(r"^## ", re.MULTILINE)


def _outside_fences(text: str) -> list[str]:
    """Lines of a Markdown text that are not inside a fenced code block."""
    out: list[str] = []
    fenced = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fenced = not fenced
            continue
        if not fenced:
            out.append(line)
    return out


def _headings(path: Path) -> list[str]:
    return [
        line for line in _outside_fences(path.read_text(encoding="utf-8")) if HEADING.match(line)
    ]


def _anchor(heading: str) -> str:
    """GitHub-style anchor: lower case, punctuation removed, spaces turned into hyphens."""
    text = heading.lstrip("#").strip().lower()
    text = re.sub(r"[^\w\s-]", "", text)
    return text.replace(" ", "-")


def _user_pages(lang: str) -> list[Path]:
    return sorted((USER_DOCS / lang).glob("*.md"))


def test_every_page_has_a_mirror_with_the_same_headings() -> None:
    es_names = {p.name for p in _user_pages("es")}
    en_names = {p.name for p in _user_pages("en")}
    assert es_names, "docs/user/es has no pages"
    assert es_names == en_names, f"pages without mirror: {sorted(es_names ^ en_names)}"
    for name in sorted(es_names):
        es_count = len(_headings(USER_DOCS / "es" / name))
        en_count = len(_headings(USER_DOCS / "en" / name))
        assert es_count == en_count, f"{name}: {es_count} headings in es, {en_count} in en"


def test_relative_links_resolve() -> None:
    pages = [p for lang in LANGS for p in _user_pages(lang)] + list(ROOT_DOCS)
    broken: list[str] = []
    for page in pages:
        for line in _outside_fences(page.read_text(encoding="utf-8")):
            for target in LINK.findall(line):
                if target.startswith(("http://", "https://", "mailto:")):
                    continue
                path_part, _, anchor = target.partition("#")
                dest = (page.parent / path_part).resolve() if path_part else page
                if not dest.exists():
                    broken.append(f"{page.relative_to(ROOT)} -> {target}")
                    continue
                if anchor and dest.suffix == ".md":
                    anchors = {_anchor(h) for h in _headings(dest)}
                    if anchor not in anchors:
                        broken.append(f"{page.relative_to(ROOT)} -> {target} (no such heading)")
    assert not broken, "broken links: " + "; ".join(broken)


def test_every_error_code_is_documented_in_both_languages() -> None:
    codes = set(ERROR_KEY.findall(ERROR_TEMPLATE.read_text(encoding="utf-8")))
    assert codes, "no error codes found in the template"
    for lang in LANGS:
        text = (USER_DOCS / lang / TROUBLESHOOTING).read_text(encoding="utf-8")
        missing = sorted(code for code in codes if f"`{code}`" not in text)
        assert not missing, f"{lang}: error codes not documented: {missing}"


def _source_startup_codes() -> set[str]:
    """Closed codes (``E_``, ``W_``, ``I_``) quoted in the start-up and backup-tool sources."""
    codes: set[str] = set()
    for path in STARTUP_SOURCES:
        codes.update(QUOTED_CODE.findall(path.read_text(encoding="utf-8")))
    return codes


def _startup_section(lang: str) -> str:
    """The text of the 'Startup codes' section of the troubleshooting page of ``lang``."""
    text = (USER_DOCS / lang / TROUBLESHOOTING).read_text(encoding="utf-8")
    heading = STARTUP_HEADING[lang]
    assert text.count(heading) == 1, f"{lang}: expected exactly one {heading!r}"
    rest = text[text.index(heading) + len(heading) :]
    end = NEXT_SECTION.search(rest)
    return rest[: end.start()] if end else rest


def test_every_startup_code_is_in_the_startup_table_of_both_languages() -> None:
    codes = _source_startup_codes()
    # The extraction itself is checked: the backup tool and the configuration codes must be found.
    assert {"E_RESTORE_INTEGRITY", "I_RESTORED", "E_TLS_MISSING", "E_DB_CORRUPT"} <= codes
    for lang in LANGS:
        section = _startup_section(lang)
        missing = sorted(code for code in codes if f"`{code}`" not in section)
        assert not missing, f"{lang}: startup codes not in the startup table: {missing}"
