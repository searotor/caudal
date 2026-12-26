"""Category names that are almost the same (1.0.2): only to suggest using the one that exists."""

from __future__ import annotations

import re
import unicodedata
from typing import Final

_WORD = re.compile(r"[^\W_]+")
# Words that join two ideas («Taxes and fees») and small words that say nothing by themselves.
_JOINERS: Final = frozenset({"y", "e", "o", "u", "and", "or"})
_SMALL: Final = frozenset({"de", "del", "la", "el", "los", "las", "en", "of", "the", "in", "for"})
_ONE_TYPO: Final = 5  # letters a name needs for one different letter to be "almost the same"
_TWO_TYPOS: Final = 10
_MAX: Final = 80  # more than a category name can have


_GENERIC: Final = frozenset({"otro", "otra", "vario", "varia", "resto", "other", "misc", "rest"})


def _singular(word: str) -> str:
    """Without the plural and the vowel before it: only to compare, not a real word."""
    if word.isdigit() or len(word) < 4:
        return word
    word = word.removesuffix("s")
    return word.removesuffix("e") if len(word) > 4 else word


def _words(name: str) -> list[str]:
    text = unicodedata.normalize("NFKD", name[:_MAX].casefold())
    plain = "".join(c for c in text if not unicodedata.combining(c))[:_MAX]
    plain = plain.replace("&", " and ")[:_MAX]
    return [_singular(w) for w in _WORD.findall(plain) if w not in _SMALL]


def _distance(a: str, b: str, limit: int) -> int:
    """Edits between two short names, or ``limit + 1`` when there are more."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        now = [i]
        for j, y in enumerate(b, 1):
            now.append(min(before[j] + 1, now[j - 1] + 1, before[j - 1] + (x != y)))
        if min(now) > limit:
            return limit + 1
        before = now
    return min(before[-1], limit + 1)


def is_generic(name: str) -> bool:
    """«Other», «Various»: a name that every category may have among its own."""
    words = _words(name)
    return bool(words) and words[0] in _GENERIC


def similar_names(a: str, b: str) -> bool:
    """The same words but for accents, punctuation, number or a typo («Restaurantes» and
    «Restaurante»), or one is the first part of the other («Taxes» and «Taxes and fees»).
    Different figures are different names («Car 1» and «Car 2»)."""
    x, y = _words(a), _words(b)
    if not x or not y:
        return False
    if [w for w in x if w.isdigit()] != [w for w in y if w.isdigit()]:
        return False
    one, two = "".join(x), "".join(y)
    if one == two:
        return True
    short, long = sorted((x, y), key=len)
    if len(long) > len(short) and long[: len(short)] == short and long[len(short)] in _JOINERS:
        return True
    size = min(len(one), len(two))
    limit = 2 if size >= _TWO_TYPOS else 1 if size >= _ONE_TYPO else 0
    return limit > 0 and _distance(one, two, limit) <= limit
