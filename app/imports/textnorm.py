"""Text normalisation of IMPORT_PROFILES section 2.

Both sides of every comparison (headers, rules, ``match``, ``ignore_rows``, holder aliases) go
through :func:`normalize_text`: Unicode NFC, BOM removed, non-breaking spaces turned into spaces,
ends trimmed, runs of whitespace reduced to one space and ``casefold``. Accents DO count.
"""

from __future__ import annotations

import unicodedata

_NBSP_LIKE = {"\u00a0": " ", "\u202f": " ", "\u2007": " "}


def normalize_text(value: str) -> str:
    """Normalise ``value`` for literal comparison (equals / starts_with / contains)."""
    text = unicodedata.normalize("NFC", value).replace("\ufeff", "")
    for src, dst in _NBSP_LIKE.items():
        text = text.replace(src, dst)
    text = " ".join(text.split())
    return unicodedata.normalize("NFC", text.casefold())


def fold_accents(value: str) -> str:
    """Normalise and also drop accents (used only by the personal-data detector)."""
    decomposed = unicodedata.normalize("NFKD", normalize_text(value))
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))
