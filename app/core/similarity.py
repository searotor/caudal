"""Which texts look like the same counterparty (SPEC 16.2.7): pure, local, no service and no
language model. Nothing is shipped with it: how much a piece of text says depends only on how rare
it is among the texts of the user.

The likeness of two texts, between 0 and 1, has two parts: the pieces of three letters of their
words that they share, and the whole words that they share, both weighted by rarity. The second
only adds to the first: ``max(pieces, (pieces + words) / 2)``.

Only texts that share a rare piece are compared, so the work is bounded without reading every
pair. Scores are floats (they are not money) and every sum runs in a fixed order.
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

# Chosen with the invented pairs of tests/core/test_similarity.py: every pair that is the same
# scores at least 0.78 there, and every pair that is not, at most 0.67.
THRESHOLD: Final = 0.75
MAX_TEXTS: Final = 5_000
MAX_COMPARISONS: Final = 500_000
_RARE: Final = 50  # a piece in more texts than this does not bring two of them together
_BLOCKS: Final = 4  # the rarest pieces of each text that are looked up


@dataclass(frozen=True, slots=True)
class Text:
    key: str
    words: tuple[str, ...]  # without numbers and references
    side: str  # only texts of the same side are compared


@dataclass(frozen=True, slots=True)
class Pair:
    first: str  # keys, first < second
    second: str
    score: float


class TooManyTexts(Exception):
    """More texts, or more pairs to compare, than the limits: nothing is proposed."""


def _pieces(words: Sequence[str]) -> frozenset[str]:
    out: set[str] = set()
    for word in words:
        padded = f" {word} "
        out.update(padded[i : i + 3] for i in range(len(padded) - 2))
    return frozenset(out)


def _weights(sets: Sequence[frozenset[str]]) -> dict[str, float]:
    found = Counter(item for items in sets for item in items)
    return {item: math.log1p(len(sets) / n) for item, n in found.items()}


def _shared(
    first: frozenset[str],
    second: frozenset[str],
    weight: dict[str, float],
    totals: float,
) -> float:
    """Weighted Dice coefficient; `totals` is the weight of both sets together."""
    common = first & second
    if not common:
        return 0.0
    return 2 * math.fsum(map(weight.__getitem__, common)) / totals


def similar_pairs(texts: Sequence[Text], *, threshold: float = THRESHOLD) -> list[Pair]:
    """The pairs that score `threshold` or more, best first. Raises `TooManyTexts`."""
    if len(texts) > MAX_TEXTS:
        raise TooManyTexts
    ordered = sorted(texts, key=lambda t: t.key)
    pieces = [_pieces(t.words) for t in ordered]
    words = [frozenset(t.words) for t in ordered]
    piece_weight, word_weight = _weights(pieces), _weights(words)
    piece_total = [math.fsum(map(piece_weight.__getitem__, p)) for p in pieces]
    word_total = [math.fsum(map(word_weight.__getitem__, w)) for w in words]
    holders: dict[tuple[str, str], list[int]] = defaultdict(list)
    for index, items in enumerate(pieces):
        for item in items:
            holders[(ordered[index].side, item)].append(index)
    candidates: set[tuple[int, int]] = set()
    for index, items in enumerate(pieces):
        side = ordered[index].side
        rare = sorted(
            (len(holders[(side, item)]), item)
            for item in items
            if 1 < len(holders[(side, item)]) <= _RARE
        )
        for _, item in rare[:_BLOCKS]:
            candidates.update((index, other) for other in holders[(side, item)] if other > index)
        if len(candidates) > MAX_COMPARISONS:
            raise TooManyTexts
    out = []
    for a, b in candidates:
        by_pieces = _shared(pieces[a], pieces[b], piece_weight, piece_total[a] + piece_total[b])
        if (by_pieces + 1) / 2 < threshold:  # not even every word in common would reach it
            continue
        by_words = _shared(words[a], words[b], word_weight, word_total[a] + word_total[b])
        score = max(by_pieces, (by_pieces + by_words) / 2)
        if score >= threshold:
            out.append(Pair(ordered[a].key, ordered[b].key, score))
    return sorted(out, key=lambda p: (-p.score, p.first, p.second))
