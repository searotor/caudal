"""The classifier and the recurrence detection give the same answers as before they were made
faster (1.0.0rc3): digests of invented books, computed with the code from before."""

from __future__ import annotations

import hashlib
import random
from collections.abc import Hashable
from datetime import date, timedelta
from decimal import Decimal

from app.core.calc.recurring import recurring_movements
from app.core.suggest import CategoryKindName, CategoryModel, Context, Example, significant_words

SYLLABLES = ("ro", "ka", "mi", "ten", "sol", "var", "lu", "pex", "dra", "non", "Bí", "ger", "Ç")
KINDS: dict[int, CategoryKindName] = {
    **dict.fromkeys(range(1, 9), "expense"),
    9: "income",
    10: "internal",
}
ODD = ("", "a", "ab1", "x123", "2024", "a1b2c3", "²³⁴", "三二一", "ref-99", "Ünï_cödé 7")


def _shop(rng: random.Random) -> str:
    return " ".join("".join(rng.choice(SYLLABLES) for _ in range(3)) for _ in range(2))


def _book() -> tuple[CategoryModel, list[tuple[Decimal, str, str | None, Context]]]:
    rng = random.Random(11)
    shops = [_shop(rng) for _ in range(60)]

    def movement(i: int) -> tuple[Decimal, str, str | None, Context]:
        shop = rng.randrange(len(shops))
        sign = 1 if shop % 9 == 8 else -1
        amount = Decimal(sign * rng.randrange(100, 20000)) / 100
        text = f"card {shops[shop]} {rng.choice(ODD)} {rng.randrange(10**5)}"
        context = Context(
            date(2023, 1, 1) + timedelta(days=rng.randrange(700)),
            rng.randrange(1, 4),
            rng.randrange(1, 3),
            rng.choice(("none", "monthly", "yearly")),
        )
        return amount, text, shops[shop] if i % 2 else None, context

    examples = []
    for i in range(1500):
        amount, text, party, context = movement(i)
        kind = (hash_of(party or text.split()[1]) % 8) + 1 if amount < 0 else 9
        examples.append(Example(amount, text, party, kind, context))
    return CategoryModel(examples, KINDS), [movement(i) for i in range(600)]


# computed with app/core/suggest.py and app/core/calc/recurring.py of 1.0.0rc3 before the change
ANSWERS = "6f93ce3134354980b0880143db1c99d8a807aa00ff9addc803d0df2cbb35a067"
WORDS = "c7ce4aa19a1991c188b7593265a1f1d843b59bfaf1f0c99310c6b50baafa1f51"
RECURRENCE = "6f101d620cb7348837d2c23a4e9b2acc1ed4289c4ee65d821106389eeda69842"


def hash_of(text: str) -> int:
    return hashlib.sha256(text.encode()).digest()[0]


def _digest(value: object) -> str:
    return hashlib.sha256(repr(value).encode()).hexdigest()


def _answers() -> str:
    model, asked = _book()
    out: list[object] = []
    for amount, text, party, context in [*asked, *asked[:50]]:  # the second time, from memory
        found = model.suggest(amount, text, party, context)
        out.append(
            None
            if found is None
            else (found.category_id, f"{found.confidence:.9f}", found.evidence)
        )
    return _digest(out)


def _words() -> str:
    rng = random.Random(3)
    alphabet = "abcÑé 019²三_-./Ⅻ½"
    texts = ["".join(rng.choice(alphabet) for _ in range(40)) for _ in range(3000)]
    return _digest([significant_words(t) for t in [*texts, *ODD]])


def _recurrence() -> str:
    rng = random.Random(7)
    entries: list[tuple[int, Hashable, date, Decimal]] = []
    for group in range(300):
        step = rng.choice((7, 30, 31, 91, 365, 45))
        day = date(2016, 1, 1) + timedelta(days=rng.randrange(900))
        base = rng.randrange(500, 9000)
        for _ in range(rng.randrange(1, 30)):
            day += timedelta(days=step + rng.randrange(-3, 4))
            amount = Decimal(base + rng.randrange(-base // 8, base // 8)) / -100
            entries.append((len(entries), group, day, amount))
    return _digest(sorted(recurring_movements(entries).items()))


def test_suggestions_are_unchanged() -> None:
    assert _answers() == ANSWERS


def test_significant_words_are_unchanged() -> None:
    assert _words() == WORDS


def test_recurrence_is_unchanged() -> None:
    assert _recurrence() == RECURRENCE
