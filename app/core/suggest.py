"""Category suggestions learned from the user's own book: pure, no database, no network.

A small multinomial naive Bayes over the words and character 4-grams of the description and the
counterparty, plus a few facts of the movement (size of the amount, day of the month, weekday,
whether it repeats, account and institution), one independent model for money in and one for money
out. Nothing is shipped with the program and no word, shop or bank is known to it: it only counts
what the categorised movements it is given have in common.

Memory and time are bounded whatever the texts say (they come from imported files): features
are hashed into a fixed table, each text gives at most ``_MAX_FEATURES`` of them and training
stops when the features of the distinct texts reach ``_FEATURE_BUDGET`` (the newest examples
count first).

Scores are floats (they are not money) and every sum runs in a fixed order, so the same examples
always give the same answer.

``confidence = share x familiarity``:

- *share* is the softmax of the per-feature log-likelihood of each category (how clearly the
  winner beats the others);
- *familiarity* is the weighted fraction of the features of the text that the winning category
  has already seen (how much of the text is known at all), so a new shop scores low even when it
  shares words such as «compra» or «recibo» with everything else.

Features weigh more the fewer categories have them: boilerplate counts little.

The facts of the movement are added to the score, each with its own weight: they decide between
categories that share a text (a fixed monthly transfer and a one-off one to the same person), and
never make a suggestion by themselves, because a text with no known feature gets none and
*familiarity* looks at the text alone.
"""

from __future__ import annotations

import math
import re
import zlib
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import lru_cache
from typing import Final, Literal

from app.core.textnorm import search_fold

CategoryKindName = Literal["income", "expense", "internal"]

MIN_EXAMPLES: Final = 3  # a category with fewer examples (on that side) is never proposed
MAX_TRAINING: Final = 50_000
SHOW_THRESHOLD: Final = 0.60  # below it nothing is proposed
CONFIDENT_THRESHOLD: Final = 0.90  # from here on a suggestion is accepted in one go

_MAX_TEXT: Final = 500
_MAX_WORDS: Final = 24  # per field
_MAX_WORD: Final = 24
_GRAM: Final = 4
_GRAM_CHARS: Final = 12  # 4-grams come from the start of a word only
_MAX_FEATURES: Final = 150  # per text
_FEATURE_BUDGET: Final = 2_000_000  # features of the distinct texts of one training
_BUCKETS: Final = 1 << 18  # hash table of the words, and another of the 4-grams
_GRAM_WEIGHT: Final = 0.3
_ALPHA: Final = 0.1  # additive smoothing
_SHARPNESS: Final = 3.0
_WORD = re.compile(r"[^\W_]+")

# The facts of a movement and how much each one says. Their values are a handful per kind (only
# accounts and institutions grow with the book), so they add little memory.
_CONTEXT_WEIGHT: Final = {
    "amount": 1.0,
    "recurrence": 1.0,
    "account": 0.5,
    "day": 0.4,
    "institution": 0.2,
    "weekday": 0.2,
}
_CONTEXT_ALPHA: Final = 0.5
_DAY_BUCKET: Final = 5

_Text = tuple[tuple[str, ...], tuple[str, ...]]  # words of the description, of the counterparty


@dataclass(frozen=True, slots=True)
class Context:
    """What is known of a movement besides its texts and amount; ``None`` or ``""`` when not.
    ``recurrence`` is ``"none"`` for a movement that was looked at and does not repeat."""

    on: date | None = None
    account_id: int | None = None
    institution_id: int | None = None
    recurrence: str = ""


@dataclass(frozen=True, slots=True)
class Example:
    """A movement whose category the user or a rule has set."""

    amount: Decimal
    description: str | None
    counterparty: str | None
    category_id: int
    context: Context = field(default_factory=Context)


@dataclass(frozen=True, slots=True)
class Evidence:
    """Why a category is proposed, in counts and yes/no only: no text of other movements."""

    count: int  # examples of the category that share the most telling part of the text
    amount: bool  # most of its examples have an amount of a similar size
    recurring: bool  # the movement repeats, as most of them do
    account: bool  # most of them are in this account
    day: bool  # most of them fall around this day of the month


@dataclass(frozen=True, slots=True)
class Suggestion:
    category_id: int
    confidence: float  # 0..1
    evidence: Evidence | None = None

    @property
    def confident(self) -> bool:
        return self.confidence >= CONFIDENT_THRESHOLD


def significant_words(value: str | None) -> tuple[str, ...]:
    """Folded words of ``value``. Words that are mostly a reference (three or more digits, which
    includes every number) are dropped, so «SHOP 1234» and «SHOP 987» are the same text."""
    if not value:
        return ()
    out: list[str] = []
    for word in _WORD.findall(search_fold(value[:_MAX_TEXT])):
        if len(word) < 2:
            continue
        # a word of letters only has no digit: not worth counting them
        if not word.isalpha() and (word.isdigit() or sum(map(str.isdigit, word)) >= 3):
            continue
        out.append(word[:_MAX_WORD])
        if len(out) == _MAX_WORDS:
            break
    return tuple(out)


@lru_cache(maxsize=1 << 16)  # names are short: a word or 4 characters
def _bucket(name: str, gram: bool) -> int:
    """A stable hash (``hash()`` changes between processes). The low bit says «4-gram»."""
    return (zlib.crc32(name.encode("utf-8", "replace")) & (_BUCKETS - 1)) << 1 | gram


def _features(text: _Text) -> tuple[int, ...]:
    """The features of a text, unique and at most ``_MAX_FEATURES``: its words first (also marked
    as counterparty words), then the character 4-grams of each word."""
    found: dict[int, None] = {}  # insertion order: the same text, the same features
    description, counterparty = text
    words = (*counterparty, *description)
    for word in counterparty:
        found[_bucket("c" + word, False)] = None
    for word in words:
        found[_bucket("w" + word, False)] = None
    for word in words:
        if len(found) >= _MAX_FEATURES:
            break
        padded = f" {word[:_GRAM_CHARS]} "
        for i in range(len(padded) - _GRAM + 1):
            found[_bucket(padded[i : i + _GRAM], True)] = None
    return tuple(found)[:_MAX_FEATURES]


def _amount_bucket(amount: Decimal) -> int:
    """Half-octaves of the size: 100 and 110 are alike, 100 and 200 are not."""
    return round(math.log2(min(max(float(abs(amount)), 0.01), 1e18)) * 2)


def _facts(amount: Decimal, context: Context) -> tuple[tuple[str, int | str], ...]:
    out: list[tuple[str, int | str]] = [("amount", _amount_bucket(amount))]
    if context.on is not None:
        out.append(("day", (context.on.day - 1) // _DAY_BUCKET))
        out.append(("weekday", context.on.weekday()))
    if context.account_id is not None:
        out.append(("account", context.account_id))
    if context.institution_id is not None:
        out.append(("institution", context.institution_id))
    if context.recurrence:
        out.append(("recurrence", context.recurrence))
    return tuple(out)


def _side(amount: Decimal) -> int:
    return 1 if amount > 0 else -1


def _side_accepts(side: int, kind: str) -> bool:
    """Money in is never an expense category and money out never an income one."""
    return kind == "internal" or kind == ("income" if side > 0 else "expense")


class _Side:
    """The model of one sign."""

    def __init__(
        self,
        documents: Counter[tuple[_Text, int]],
        features: dict[_Text, tuple[int, ...]],
        facts: Counter[tuple[str, int | str, int]],
    ) -> None:
        # kind of fact -> value -> category -> examples; and the examples that have each kind
        self.facts: dict[str, dict[int | str, dict[int, int]]] = defaultdict(dict)
        self.fact_totals: dict[str, Counter[int]] = defaultdict(Counter)
        for (name, value, category), n in facts.items():
            self.facts[name].setdefault(value, {})[category] = n
            self.fact_totals[name][category] += n
        self.examples: Counter[int] = Counter()
        self.counts: dict[int, dict[int, int]] = defaultdict(dict)
        totals: Counter[int] = Counter()
        for (text, category), n in documents.items():
            found = features[text]
            self.examples[category] += n
            totals[category] += n * len(found)
            for feature in found:
                row = self.counts[feature]
                row[category] = row.get(category, 0) + n
        self.categories = sorted(self.examples)
        everything = sum(self.examples.values())
        size = len(self.counts)
        self.prior = {c: math.log(self.examples[c] / everything) for c in self.categories}
        self.denominator = {c: math.log(totals[c] + _ALPHA * size) for c in self.categories}
        self.eligible = frozenset(c for c, n in self.examples.items() if n >= MIN_EXAMPLES)
        # terms of the score that depend on the model only, kept as they are first needed
        self._gains: dict[int, float] = {}  # count -> log(count + alpha) - log(alpha)
        self._fact_terms: dict[tuple[str, int | str], tuple[tuple[int, float], ...]] = {}

    def _terms(self, name: str, value: int | str) -> tuple[tuple[int, float], ...]:
        """What the fact adds to each category; empty when it says nothing."""
        found = self._fact_terms.get((name, value))
        if found is None:
            values = self.facts.get(name)
            row = None if values is None else values.get(value)
            if values is None or row is None or len(values) < 2:
                return ()  # never seen, or the same everywhere (not kept: values are unbounded)
            totals = self.fact_totals[name]
            smoothing = _CONTEXT_ALPHA * (len(values) + 1)
            found = self._fact_terms[(name, value)] = tuple(
                (
                    c,
                    _CONTEXT_WEIGHT[name]
                    * math.log((row.get(c, 0) + _CONTEXT_ALPHA) / (totals[c] + smoothing)),
                )
                for c in self.categories
            )
        return found

    def best(
        self, features: tuple[int, ...], facts: tuple[tuple[str, int | str], ...]
    ) -> tuple[int, float, Evidence] | None:
        n = len(self.categories)
        unseen = math.log(_ALPHA)
        score = dict.fromkeys(self.categories, 0.0)
        known_weight = 0.0  # weight of the features some category has seen
        total_weight = 0.0
        weighted: list[tuple[float, dict[int, int]]] = []
        for feature in features:
            row = self.counts.get(feature)
            base = _GRAM_WEIGHT if feature & 1 else 1.0
            weight = base * math.log1p(n / len(row) if row else n)
            total_weight += weight
            if row:
                known_weight += weight
                weighted.append((weight, row))
        if not known_weight:
            return None
        # every category starts as if it had seen none of the known features
        floor = sum(w for w, _ in weighted) * unseen
        for c in self.categories:
            score[c] = floor
        gains = self._gains
        for weight, row in weighted:
            for c, count in row.items():
                gain = gains.get(count)
                if gain is None:
                    gain = gains[count] = math.log(count + _ALPHA) - unseen
                score[c] += weight * gain
        for c in self.categories:
            score[c] -= known_weight * self.denominator[c]
            score[c] = score[c] / known_weight * _SHARPNESS + self.prior[c] / len(weighted)
        for name, value in facts:
            for c, term in self._terms(name, value):
                score[c] += term
        winner = max(self.categories, key=lambda c: (score[c], -c))
        if winner not in self.eligible:
            return None
        share = 1.0 / sum(math.exp(min(0.0, score[c] - score[winner])) for c in self.categories)
        familiarity = sum(w for w, row in weighted if winner in row) / total_weight
        return winner, share * familiarity, self._evidence(winner, weighted, features, facts)

    def _evidence(
        self,
        winner: int,
        weighted: list[tuple[float, dict[int, int]]],
        features: tuple[int, ...],
        facts: tuple[tuple[str, int | str], ...],
    ) -> Evidence:
        # words say more than 4-grams; among them, a rare one that many examples share
        best = (False, 0.0, 0)
        for feature in features:
            row = self.counts.get(feature)
            if row is None or winner not in row:
                continue
            weight = math.log1p(len(self.categories) / len(row))
            key = (not feature & 1, weight * math.log1p(row[winner]), row[winner])
            best = max(best, key)

        def usual(name: str, value: int | str, spread: int = 0) -> bool:
            values = self.facts.get(name)
            total = self.fact_totals[name][winner] if values is not None else 0
            if values is None or not total:
                return False
            if isinstance(value, int) and spread:
                n = sum(
                    values.get(v, {}).get(winner, 0)
                    for v in range(value - spread, value + spread + 1)
                )
            else:
                n = values.get(value, {}).get(winner, 0)
            return 2 * n >= total

        known = dict(facts)
        account = known.get("account")
        day = known.get("day")
        repeats = known.get("recurrence", "none")
        return Evidence(
            count=best[2],
            amount=usual("amount", known["amount"], 1),
            recurring=repeats != "none" and usual("recurrence", repeats),
            account=account is not None
            and len(self.facts.get("account", ())) > 1
            and usual("account", account),
            day=day is not None and usual("day", day),
        )


class CategoryModel:
    """Trained once from ``examples``; ``kinds`` maps each usable category to its kind (the
    examples of any other category, an archived one for instance, are ignored)."""

    def __init__(self, examples: Iterable[Example], kinds: dict[int, CategoryKindName]) -> None:
        documents: dict[int, Counter[tuple[_Text, int]]] = {1: Counter(), -1: Counter()}
        words: dict[str | None, tuple[str, ...]] = {}

        def tokens(value: str | None) -> tuple[str, ...]:
            found = words.get(value)
            if found is None:
                found = words[value] = significant_words(value)
            return found

        features: dict[_Text, tuple[int, ...]] = {}
        facts: dict[int, Counter[tuple[str, int | str, int]]] = {1: Counter(), -1: Counter()}
        budget = _FEATURE_BUDGET
        used = 0
        for example in examples:
            if used == MAX_TRAINING:
                break
            kind = kinds.get(example.category_id)
            if kind is None or not example.amount:
                continue
            side = _side(example.amount)
            if not _side_accepts(side, kind):
                continue
            text = (tokens(example.description), tokens(example.counterparty))
            if text == ((), ()):
                continue
            if text not in features:
                found = _features(text)
                if len(found) > budget:
                    break
                budget -= len(found)
                features[text] = found
            documents[side][(text, example.category_id)] += 1
            for name, value in _facts(example.amount, example.context):
                facts[side][(name, value, example.category_id)] += 1
            used += 1
        self._sides = {
            side: _Side(docs, features, facts[side]) for side, docs in documents.items() if docs
        }
        self._features: dict[_Text, tuple[int, ...]] = {}
        self._answers: dict[
            tuple[int, _Text, tuple[tuple[str, int | str], ...]], Suggestion | None
        ] = {}

    def suggest(
        self,
        amount: Decimal,
        description: str | None,
        counterparty: str | None,
        context: Context | None = None,
    ) -> Suggestion | None:
        """The category to propose, or ``None`` when there is no good enough one."""
        if not amount:
            return None
        side = _side(amount)
        model = self._sides.get(side)
        if model is None:
            return None
        text = (significant_words(description), significant_words(counterparty))
        facts = _facts(amount, context or Context())
        key = (side, text, facts)
        if key not in self._answers:
            known = self._features.get(text)
            if known is None:
                known = self._features[text] = _features(text)
            found = model.best(known, facts)
            self._answers[key] = (
                None if found is None or found[1] < SHOW_THRESHOLD else Suggestion(*found)
            )
        return self._answers[key]
