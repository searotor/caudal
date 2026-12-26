"""Learned category suggestions: the classifier. Invented shops only."""

from __future__ import annotations

import random
import string
import time
import tracemalloc
from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.suggest import (
    _MAX_FEATURES,
    CONFIDENT_THRESHOLD,
    MIN_EXAMPLES,
    SHOW_THRESHOLD,
    CategoryKindName,
    CategoryModel,
    Context,
    Evidence,
    Example,
    _features,
)

KINDS: dict[int, CategoryKindName] = {1: "expense", 2: "expense", 3: "income", 4: "internal"}
OUT, IN = Decimal("-12.50"), Decimal("12.50")


def examples(text: str, category: int, n: int = 4, amount: Decimal = OUT) -> list[Example]:
    return [Example(amount, f"{text} {1000 + i}", None, category) for i in range(n)]


BOOK = [
    *examples("COMPRA TARJETA ZANAHORIA AZUL", 1),
    *examples("COMPRA TARJETA CINE QUIMERA", 2),
    *examples("NOMINA TALLERES FANTASIA", 3, amount=IN),
]


def test_proposes_the_category_of_the_same_shop_ignoring_numbers_and_case() -> None:
    model = CategoryModel(BOOK, KINDS)
    found = model.suggest(OUT, "compra tarjeta Zanahoria Azúl 987654 REF12345X", None)
    assert found is not None
    assert found.category_id == 1
    assert SHOW_THRESHOLD <= found.confidence <= 1
    assert found.confident == (found.confidence >= CONFIDENT_THRESHOLD)


def test_the_counterparty_is_used() -> None:
    book = [Example(OUT, None, "Zanahoria Azul SL", 1)] * 4 + [
        Example(OUT, None, "Cine Quimera SA", 2)
    ] * 4
    found = CategoryModel(book, KINDS).suggest(OUT, None, "Cine Quimera SA")
    assert found is not None
    assert found.category_id == 2


def test_unknown_or_empty_text_proposes_nothing() -> None:
    model = CategoryModel(BOOK, KINDS)
    assert model.suggest(OUT, "FERRETERIA BOREAL", None) is None
    assert model.suggest(OUT, "COMPRA TARJETA FERRETERIA BOREAL", None) is None  # boilerplate
    assert model.suggest(OUT, "12345 999", None) is None
    assert model.suggest(OUT, None, None) is None
    assert model.suggest(Decimal(0), "ZANAHORIA AZUL", None) is None


def test_minimum_examples() -> None:
    few = examples("ZANAHORIA AZUL", 1, n=MIN_EXAMPLES - 1)
    assert CategoryModel(few, KINDS).suggest(OUT, "ZANAHORIA AZUL", None) is None
    enough = examples("ZANAHORIA AZUL", 1, n=MIN_EXAMPLES)
    assert CategoryModel(enough, KINDS).suggest(OUT, "ZANAHORIA AZUL", None) is not None


def test_sign_and_kind_must_agree() -> None:
    model = CategoryModel(BOOK, KINDS)
    assert model.suggest(IN, "COMPRA TARJETA ZANAHORIA AZUL", None) is None
    assert model.suggest(OUT, "NOMINA TALLERES FANTASIA", None) is None
    found = model.suggest(IN, "NOMINA TALLERES FANTASIA", None)
    assert found is not None
    assert found.category_id == 3
    # an income filed as money out (and an expense as money in) teaches nothing
    wrong = examples("RETENCION RARA", 3, amount=OUT)
    assert CategoryModel(wrong, KINDS).suggest(OUT, "RETENCION RARA", None) is None
    internal = examples("HUCHA PROPIA", 4, amount=IN) + examples("HUCHA PROPIA", 4)
    both = CategoryModel(internal, KINDS)
    assert both.suggest(IN, "HUCHA PROPIA", None) is not None
    assert both.suggest(OUT, "HUCHA PROPIA", None) is not None


def test_a_text_of_two_categories_is_not_proposed() -> None:
    book = examples("BAZAR DUAL", 1) + examples("BAZAR DUAL", 2)
    assert CategoryModel(book, KINDS).suggest(OUT, "BAZAR DUAL", None) is None


def test_categories_without_a_kind_are_ignored() -> None:
    model = CategoryModel(examples("ZANAHORIA AZUL", 99), KINDS)
    assert model.suggest(OUT, "ZANAHORIA AZUL", None) is None


def test_deterministic_whatever_the_order_of_the_examples() -> None:
    shuffled = BOOK[:]
    random.Random(7).shuffle(shuffled)
    text = "TARJETA ZANAHORIA"
    first = CategoryModel(BOOK, KINDS).suggest(OUT, text, None)
    assert first == CategoryModel(BOOK, KINDS).suggest(OUT, text, None)
    assert first == CategoryModel(shuffled, KINDS).suggest(OUT, text, None)


@settings(max_examples=80, deadline=None)
@given(
    st.lists(
        st.tuples(
            st.decimals(allow_nan=False, allow_infinity=False, places=2),
            st.none() | st.text(max_size=600),
            st.none() | st.text(max_size=200),
            st.integers(1, 5),
        ),
        max_size=12,
    ),
    st.decimals(allow_nan=False, allow_infinity=False, places=2),
    st.none() | st.text(max_size=600),
    st.none() | st.text(max_size=200),
)
def test_never_raises_on_arbitrary_text(
    rows: list[tuple[Decimal, str | None, str | None, int]],
    amount: Decimal,
    description: str | None,
    counterparty: str | None,
) -> None:
    model = CategoryModel([Example(*r) for r in rows] + BOOK, KINDS)
    found = model.suggest(amount, description, counterparty)
    assert found is None or SHOW_THRESHOLD <= found.confidence <= 1


@pytest.mark.slow
def test_training_on_the_largest_set_is_fast() -> None:
    rng = random.Random(1)

    def name() -> str:
        return "".join(rng.choice("baroluti") for _ in range(8))

    book = [
        Example(OUT, f"COMPRA {name()} {name()} {name()}", None, rng.randint(1, 2))
        for _ in range(50_000)
    ]
    start = time.perf_counter()
    CategoryModel(book, KINDS)
    assert time.perf_counter() - start < 5  # under 1 s measured; room for slow CI


def test_a_text_gives_a_bounded_number_of_features() -> None:
    words = tuple(f"{chr(97 + i % 26)}{chr(97 + i // 26)}" + "xqzw" * 5 for i in range(24))
    assert len(_features((words, words[::-1]))) <= _MAX_FEATURES
    # only the start of a word gives 4-grams: these differ in their whole-word feature alone
    one = _features((("abcdefghijklmmmm",), ()))
    other = _features((("abcdefghijklnnnn",), ()))
    assert one[0] != other[0]
    assert one[1:] == other[1:]


@pytest.mark.slow
def test_training_on_hostile_texts_is_bounded_in_time_and_memory() -> None:
    rng = random.Random(1)

    def text() -> str:
        return " ".join("".join(rng.choices(string.ascii_lowercase, k=24)) for _ in range(24))

    kinds: dict[int, CategoryKindName] = dict.fromkeys(range(1, 201), "expense")
    book = [
        Example(
            Decimal(-rng.randint(1, 10**9)),
            text(),
            text(),
            rng.randint(1, 200),
            Context(date(2025, 1, 1 + rng.randrange(28)), rng.randint(1, 500), i % 50, "none"),
        )
        for i in range(50_000)
    ]
    tracemalloc.start()
    try:
        start = time.perf_counter()
        model = CategoryModel(book, kinds)
        elapsed = time.perf_counter() - start
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert peak < 600_000_000  # about 350 MB measured
    assert elapsed < 60  # traced; about 2 s without it
    start = time.perf_counter()
    for _ in range(500):
        model.suggest(OUT, text(), text())
    assert time.perf_counter() - start < 10


# ------------------------------------------------------------------ the facts of a movement

STUDIES, GIFTS = 1, 2


def _transfer(amount: int, on: date, category: int, recurrence: str) -> Example:
    return Example(
        Decimal(-amount),
        "TRANSFERENCIA A MARIO INVENTADO",
        "Mario Inventado",
        category,
        Context(on, 1, 1, recurrence),
    )


def _family() -> CategoryModel:
    """A fixed monthly allowance for studies and one-off transfers to the same person."""
    book = [_transfer(400, date(2025, month, 2), STUDIES, "monthly") for month in range(1, 13)]
    book += [
        _transfer(amount, date(2025, month, 9 + month), GIFTS, "none")
        for month, amount in enumerate((15, 30, 60, 25, 90, 40, 20, 120), 1)
    ]
    return CategoryModel(book, KINDS)


def test_the_same_payee_is_told_apart_by_amount_and_recurrence() -> None:
    model = _family()

    def ask(amount: int, on: date, recurrence: str) -> int:
        found = model.suggest(
            Decimal(-amount),
            "TRANSFERENCIA A MARIO INVENTADO",
            "Mario Inventado",
            Context(on, 1, 1, recurrence),
        )
        assert found is not None
        assert found.confident
        return found.category_id

    assert ask(400, date(2026, 1, 2), "monthly") == STUDIES
    assert ask(35, date(2026, 1, 19), "none") == GIFTS
    # without those facts the two cannot be told apart
    assert model.suggest(Decimal(-35), "TRANSFERENCIA A MARIO INVENTADO", None) != model.suggest(
        Decimal(-400), "TRANSFERENCIA A MARIO INVENTADO", None
    )


def test_the_suggestion_says_why_in_counts_only() -> None:
    found = _family().suggest(
        Decimal(-400),
        "TRANSFERENCIA A MARIO INVENTADO",
        "Mario Inventado",
        Context(date(2026, 1, 2), 1, 1, "monthly"),
    )
    assert found is not None
    # one account in the whole book: «same account» would say nothing
    assert found.evidence == Evidence(12, amount=True, recurring=True, account=False, day=True)


def test_the_facts_never_suggest_for_an_unknown_text() -> None:
    assert (
        _family().suggest(
            Decimal(-400), "FERRETERIA BOREAL", None, Context(date(2026, 1, 2), 1, 1, "monthly")
        )
        is None
    )


@settings(max_examples=60, deadline=None)
@given(
    st.decimals(allow_nan=False, allow_infinity=False),
    st.none() | st.dates(),
    st.none() | st.integers(),
    st.sampled_from(["", "none", "monthly", "yearly"]),
)
def test_any_amount_and_context_are_accepted(
    amount: Decimal, on: date | None, account: int | None, recurrence: str
) -> None:
    context = Context(on, account, account, recurrence)
    model = CategoryModel([*BOOK, Example(amount, "ZANAHORIA AZUL", None, 1, context)], KINDS)
    model.suggest(amount, "ZANAHORIA AZUL", None, context)


def test_evidence_counts_stay_within_the_book() -> None:
    days = [date(2025, 1, 1) + timedelta(days=37 * i) for i in range(4)]
    book = [
        Example(OUT, "ZANAHORIA AZUL", None, 1, Context(d, i, 1, "none"))
        for i, d in enumerate(days)
    ]
    found = CategoryModel(book, KINDS).suggest(OUT, "ZANAHORIA AZUL", None, Context(days[0], 0, 1))
    assert found is not None
    assert found.evidence is not None
    assert found.evidence.count == 4
    assert not found.evidence.recurring
