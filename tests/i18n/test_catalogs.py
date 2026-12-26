"""Phase 5 criteria 5 and 9-5c: es/en catalogs complete, categories in the catalogs."""

from __future__ import annotations

import importlib.util
import re
import shutil
import subprocess
from pathlib import Path
from types import ModuleType

import pytest
from babel.messages.pofile import read_po

from app.db.category_catalog import CATALOG_LOCALES, SEED_CATEGORIES, seed_name
from app.i18n import (
    DEFAULT_LOCALE,
    SUPPORTED_LOCALES,
    negotiate_locale,
    translate,
    translate_context,
    translations,
)
from app.i18n.catalog import LOCALE_DIR, po_path

REPO = Path(__file__).resolve().parents[2]
PLACEHOLDER = re.compile(r"\{[a-z_]+\}|%\([a-z_]+\)s|%[sd]")


def _script() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "update_catalogs", REPO / "scripts" / "update_catalogs.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _catalog(locale: str):  # type: ignore[no-untyped-def]
    with po_path(locale).open("rb") as handle:
        return read_po(handle, locale=locale)


@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_no_untranslated_strings_with_babel(locale: str) -> None:
    catalog = _catalog(locale)
    entries = [msg for msg in catalog if msg.id]
    assert len(entries) >= 40
    for msg in entries:
        assert msg.string and (msg.string if isinstance(msg.string, str) else all(msg.string))
        assert not msg.fuzzy, msg.id


@pytest.mark.skipif(shutil.which("msgfmt") is None, reason="GNU gettext is not installed")
@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
def test_msgfmt_statistics_report_zero_untranslated(locale: str, tmp_path: Path) -> None:
    result = subprocess.run(  # noqa: S603 - fixed tool, repository file, no user input
        [
            shutil.which("msgfmt") or "msgfmt",
            "--check", "--statistics", "-o", str(tmp_path / "out.mo"), str(po_path(locale)),
        ],
        capture_output=True,
        text=True,
        check=True,
        env={"LC_ALL": "C", "LANGUAGE": "en", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"},
    )  # fmt: skip
    text = result.stderr + result.stdout
    assert "untranslated" not in text and "fuzzy" not in text, text
    assert re.search(r"\b[1-9][0-9]* translated messages?\b", text), text


def test_the_template_is_up_to_date() -> None:
    """A new `N_`/`_()` string without ``scripts/update_catalogs.py`` fails here."""
    assert _script().main(["--check"]) == 0
    template = read_po((LOCALE_DIR / "messages.pot").open("rb"))
    for locale in SUPPORTED_LOCALES:
        have = {(msg.id, msg.context) for msg in _catalog(locale) if msg.id}
        assert have == {(msg.id, msg.context) for msg in template if msg.id}


def test_placeholders_are_the_same_in_both_languages() -> None:
    es, en = _catalog("es"), _catalog("en")
    for msg in es:
        if msg.id:
            other = en.get(msg.id, msg.context)
            assert other is not None
            assert (
                sorted(PLACEHOLDER.findall(str(msg.string)))
                == sorted(PLACEHOLDER.findall(str(other.string)))
                == sorted(PLACEHOLDER.findall(str(msg.id)))
            )


def test_seeded_categories_are_in_the_catalogs_and_the_api_works() -> None:
    assert CATALOG_LOCALES == ("es", "en")
    for locale in SUPPORTED_LOCALES:
        for seed in SEED_CATEGORIES:
            name = translate_context("category", seed.system_key, locale)
            assert name == seed_name(seed.system_key, locale) != seed.system_key
    assert seed_name("income.salary", "es") == "Nómina"
    assert seed_name("income.salary", "en") == "Salary"
    with pytest.raises(KeyError):
        seed_name("income.nonexistent", "es")


def test_translate_falls_back_to_the_message_and_unknown_locale_to_default() -> None:
    assert translate("Liquidity", "es") == "Liquidez"
    assert translate("Liquidity", "en") == "Liquidity"
    assert translate("Not in the catalog", "es") == "Not in the catalog"
    assert translate("Liquidity", "fr") == translate("Liquidity", DEFAULT_LOCALE)
    assert translations("xx").gettext("Liquidity") == "Liquidez"


@pytest.mark.parametrize(
    ("header", "stored", "expected"),
    [
        (None, None, "es"),
        ("", None, "es"),
        ("en-US,en;q=0.9,es;q=0.8", None, "en"),
        ("fr-FR,fr;q=0.9,en;q=0.5", None, "en"),
        ("es;q=0.4,en;q=0.9", None, "en"),
        ("fr,de", None, "es"),
        ("en;q=0", None, "es"),
        ("en", "es", "es"),
        ("es", "en", "en"),
        ("en", "zz", "en"),
        ("x" * 1000, None, "es"),
        ("en;q=abc, es", None, "es"),
        ("*;q=0.5", None, "es"),
    ],
)
def test_negotiate_locale(header: str | None, stored: str | None, expected: str) -> None:
    assert negotiate_locale(header, stored) == expected
