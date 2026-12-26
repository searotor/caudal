"""Text normalisation of IMPORT_PROFILES section 2, for the pure core (`app/core`).

Same function as `app/imports/textnorm.normalize_text` (a test checks that both agree on any
text): the core must not depend on `app/imports`, and category rules (SPEC 5.10) normalise their
value and the movement texts exactly like the import profiles do. Unicode NFC, BOM removed,
non-breaking spaces turned into spaces, ends trimmed, runs of whitespace reduced to one space and
``casefold``. Accents DO count.
"""

from __future__ import annotations

import functools
import unicodedata

_NBSP_LIKE = {"\u00a0": " ", "\u202f": " ", "\u2007": " "}


def normalize_text(value: str) -> str:
    """Normalise ``value`` for literal comparison (equals / starts_with / contains)."""
    text = unicodedata.normalize("NFC", value).replace("\ufeff", "")
    for src, dst in _NBSP_LIKE.items():
        text = text.replace(src, dst)
    text = " ".join(text.split())
    return unicodedata.normalize("NFC", text.casefold())


def search_fold(value: str | None) -> str:
    """``value`` for a text search (0.1.0.dev11): ``normalize_text`` without accents, so that
    «Farmacia», «FARMACIA» and «farmácia» are the same. ``""`` for ``None``. Never raises."""
    if not isinstance(value, str) or not value:
        return ""
    if value.isascii():
        # the same result for ASCII (no accents, no compatibility forms), much faster: the
        # search runs this on every concept and counterparty of the book (0.1.0.dev15)
        return " ".join(value.lower().split())
    return _search_fold_unicode(value)


@functools.lru_cache(maxsize=16384)
def _search_fold_unicode(value: str) -> str:
    """Concepts repeat (the same shop, the same payer): each one is folded once."""
    # compatibility forms first (𝑨 is A), then the case, then the accents
    folded = unicodedata.normalize("NFKD", normalize_text(value)).casefold()
    decomposed = unicodedata.normalize("NFKD", folded)
    return " ".join("".join(ch for ch in decomposed if not unicodedata.combining(ch)).split())
