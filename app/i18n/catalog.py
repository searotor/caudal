"""Load and query the gettext catalogs.

* ``N_`` and ``N_c`` mark a string for extraction without translating it (module constants,
  data tables); the real lookup happens later with ``translate`` or ``translate_context``.
* A string with no translation falls back to its msgid (the English source text); the tests
  require that no catalog entry is empty.
* ``negotiate_locale`` picks es or en from an ``Accept-Language`` header or a stored choice;
  anything unknown gives the default.
"""

from __future__ import annotations

import re
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Final, Literal

from babel.messages.mofile import write_mo
from babel.messages.pofile import read_po
from babel.support import NullTranslations, Translations

Locale = Literal["es", "en"]
SUPPORTED_LOCALES: Final[tuple[Locale, ...]] = ("es", "en")
DEFAULT_LOCALE: Final[Locale] = "es"
LOCALE_DIR: Final[Path] = Path(__file__).resolve().parent / "locale"
POT_FILE: Final[Path] = LOCALE_DIR / "messages.pot"
DOMAIN: Final = "messages"

# The header is cut to 256 characters and split in at most 20 items before this pattern is applied,
# and every repetition of the group starts with a literal "-": there is no ambiguity to explode.
# nosemgrep: python.lang.security.audit.regex-dos.regex_dos
_LANG_ITEM = re.compile(r"\s*([A-Za-z]{1,8})(?:-[A-Za-z0-9]{1,8})*\s*(?:;\s*q=([0-9.]{1,5}))?\s*")
_MAX_HEADER: Final = 256


def N_(message: str) -> str:
    """Mark ``message`` for extraction; returns it unchanged."""
    return message


def N_c(context: str, message: str) -> str:
    """Mark ``message`` with a context for extraction; returns the message unchanged."""
    del context
    return message


def po_path(locale: str) -> Path:
    if locale not in SUPPORTED_LOCALES:
        raise ValueError("E_LOCALE")
    return LOCALE_DIR / locale / "LC_MESSAGES" / f"{DOMAIN}.po"


@lru_cache(maxsize=len(SUPPORTED_LOCALES))
def _load(locale: str) -> Translations:
    with po_path(locale).open("rb") as handle:
        catalog = read_po(handle, locale=locale)
    buffer = BytesIO()
    write_mo(buffer, catalog)
    buffer.seek(0)
    return Translations(buffer, domain=DOMAIN)


def translations(locale: str) -> Translations | NullTranslations:
    """The catalog of ``locale`` (es or en); an unknown locale gives the default one."""
    return _load(locale if locale in SUPPORTED_LOCALES else DEFAULT_LOCALE)


def translate(message: str, locale: str) -> str:
    return translations(locale).gettext(message)


def translate_context(context: str, message: str, locale: str) -> str:
    return str(translations(locale).pgettext(context, message))


def _as_locale(value: str | None) -> Locale | None:
    if value == "es":
        return "es"
    if value == "en":
        return "en"
    return None


def negotiate_locale(accept_language: str | None, stored: str | None = None) -> Locale:
    """The locale for a request: the stored choice, else the best ``Accept-Language`` match."""
    chosen = _as_locale(stored)
    if chosen is not None:
        return chosen
    if not accept_language or len(accept_language) > _MAX_HEADER:
        return DEFAULT_LOCALE
    best: tuple[float, int, Locale] | None = None
    for position, item in enumerate(accept_language.split(",")[:20]):
        found = _LANG_ITEM.fullmatch(item)
        if found is None:
            continue
        lang = _as_locale(found.group(1).lower())
        if lang is None:
            continue
        try:
            weight = float(found.group(2)) if found.group(2) else 1.0
        except ValueError:
            continue
        if weight <= 0:
            continue
        candidate = (weight, -position, lang)
        if best is None or candidate > best:
            best = candidate
    return best[2] if best else DEFAULT_LOCALE
