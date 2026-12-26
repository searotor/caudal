"""Extract the translatable strings and update the .pot and the es/en .po catalogs.

    uv run python scripts/update_catalogs.py          # rewrite app/i18n/locale/*
    uv run python scripts/update_catalogs.py --check  # fail if the .pot is out of date

Existing translations are kept; new strings come out empty (msgstr "") and must be translated
by hand: the tests fail while any is missing (SPEC 13, phase 5, criterion 5). Output is
deterministic (no dates, no source locations) so that the diffs only show real changes.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path

from babel.messages.catalog import Catalog
from babel.messages.extract import DEFAULT_KEYWORDS, extract_from_dir
from babel.messages.frontend import parse_keywords, parse_mapping_cfg
from babel.messages.pofile import read_po, write_po

ROOT = Path(__file__).resolve().parent.parent
LOCALE_DIR = ROOT / "app" / "i18n" / "locale"
FIXED_DATE = datetime(2026, 1, 1, tzinfo=UTC)
KEYWORDS = {**DEFAULT_KEYWORDS, **parse_keywords(["N_", "N_c:1c,2"])}
LOCALES = ("es", "en")


def extract() -> Catalog:
    with (ROOT / "babel.cfg").open() as handle:
        mapping, options = parse_mapping_cfg(handle)
    catalog = Catalog(
        project="Caudal",
        version="",
        creation_date=FIXED_DATE,
        revision_date=FIXED_DATE,
        copyright_holder="Caudal contributors",
    )
    for _name, lineno, message, comments, context in extract_from_dir(
        str(ROOT / "app"),
        mapping,
        keywords={**KEYWORDS},
        comment_tags=("i18n:",),
        options_map=options,
    ):
        catalog.add(message, None, [], auto_comments=comments, context=context, lineno=lineno)
    return catalog


def dump(catalog: Catalog) -> bytes:
    out = BytesIO()
    write_po(out, catalog, width=100, no_location=True, include_previous=False, sort_output=True)
    return out.getvalue()


def main(argv: list[str]) -> int:
    template = extract()
    pot = dump(template)
    pot_path = LOCALE_DIR / "messages.pot"
    if "--check" in argv:
        return 0 if pot_path.exists() and pot_path.read_bytes() == pot else 1
    pot_path.write_bytes(pot)
    for locale in LOCALES:
        path = LOCALE_DIR / locale / "LC_MESSAGES" / "messages.po"
        if path.exists():
            with path.open("rb") as handle:
                catalog = read_po(handle, locale=locale)
        else:
            catalog = Catalog(locale=locale, project="Caudal", creation_date=FIXED_DATE)
        catalog.creation_date = catalog.revision_date = FIXED_DATE
        catalog.fuzzy = False
        catalog.header_comment = f"# Caudal interface translations ({locale}).\n# AGPL-3.0-only."
        catalog.last_translator = catalog.language_team = "Caudal"
        catalog.msgid_bugs_address = ""
        catalog.version = ""
        catalog.update(template, no_fuzzy_matching=True)
        for message in list(catalog):
            if message.id and message.fuzzy:
                message.flags.discard("fuzzy")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(dump(catalog))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
