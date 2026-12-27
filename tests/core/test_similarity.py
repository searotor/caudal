"""SPEC 16.2.7: invented texts, the pairs that are the same counterparty and those that are not.
The threshold was chosen with them."""

from __future__ import annotations

import random
import time

import pytest

from app.core import similarity
from app.core.similarity import THRESHOLD, Text, TooManyTexts, similar_pairs
from app.core.suggest import significant_words

SAME = (
    ("Acme Energia", "ACME ENERGIA SA"),
    ("Recibo Acme Gas", "Acme Gas"),
    ("Peliflix.com", "Peliflix"),
    ("Gimnasio Olimpo", "Gimnasio Olimpo cuota"),
    ("Supermercado La Huerta", "Supermercados La Huerta"),
    ("Farmacia del Puente", "Farmacia Puente"),
    ("Telefonia Inventada Movil", "Telefonia Inventada"),
    ("Seguros Tortuga SL", "Seguros Tortuga"),
    ("Libreria Nube Azul", "Libreria Nubeazul"),
    ("Cine Estrella 4411", "CINE ESTRELLA REF99812 online"),
)
DIFFERENT = (
    ("Supermercado El Faro", "Supermercado La Colina"),
    ("Farmacia del Parque", "Farmacia del Molino"),
    ("Piscina Olimpo", "Academia Olimpo"),
    ("Recibo Aguas Ficticias", "Recibo Luz Imaginaria"),
    ("Bar Quimera", "Bar Marisol"),
    ("Parking Centro", "Taller Centro"),
    ("Transferencia Ana Prueba", "Transferencia Luis Ejemplo"),
    ("Panaderia Girasol", "Floristeria Girasol"),
    ("Acme Seguros", "Acme Viajes"),
    ("Recibo Telefono Falso", "Recibo Basuras Invento"),
    ("Recibo Comunidad Ejemplo", "Recibo Colegio Imaginado"),
)


def text(value: str, side: str = "expense") -> Text:
    return Text(value, significant_words(value), side)


def test_the_invented_pairs() -> None:
    names = sorted({name for pair in (*SAME, *DIFFERENT) for name in pair})
    found = {
        frozenset((p.first, p.second)): p.score for p in similar_pairs([text(n) for n in names])
    }
    assert set(found) == {frozenset(pair) for pair in SAME}
    assert min(found.values()) >= 0.78 > THRESHOLD
    assert max(found.values()) <= 1


def test_identical_words_score_one_and_the_order_does_not_matter() -> None:
    a, b = Text("1", ("acme", "gas"), "expense"), Text("2", ("acme", "gas"), "expense")
    others = [text("Bar Quimera"), text("Parking Centro")]
    [pair] = similar_pairs([b, *others, a])
    assert (pair.first, pair.second) == ("1", "2")
    assert pair.score == pytest.approx(1)
    assert similar_pairs([a, b, *others]) == [pair]


def test_income_is_never_joined_with_expenses() -> None:
    assert similar_pairs([text("Acme Energia"), text("ACME ENERGIA SA", "income")]) == []


def test_the_limits_propose_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(TooManyTexts):
        similar_pairs([Text(str(n), ("x",), "expense") for n in range(similarity.MAX_TEXTS + 1)])
    monkeypatch.setattr(similarity, "MAX_COMPARISONS", 2)
    with pytest.raises(TooManyTexts):
        similar_pairs([text(f"Acme Energia {w}") for w in ("uno", "dos", "tres", "cuatro")])


def test_five_thousand_texts_take_less_than_two_seconds() -> None:
    """Invented words; each name appears alone and after a common word, so that there is work to
    do: 2,500 pairs that are the same."""
    rng = random.Random(7)

    def word() -> str:
        return "".join(
            rng.choice("bcdfglmnprstvz") + rng.choice("aeiou") + rng.choice(["", "", "n", "r", "s"])
            for _ in range(rng.randint(2, 4))
        )

    texts: list[Text] = []
    for n in range(similarity.MAX_TEXTS // 2):
        name = (word(), word())
        common = rng.choice(["recibo", "compra", "pago", "tienda"])
        texts.append(Text(f"{n:05d}a", name, "expense"))
        texts.append(Text(f"{n:05d}b", (common, *name), "expense"))
    started = time.perf_counter()
    pairs = similar_pairs(texts)
    assert time.perf_counter() - started < 2
    assert sum(p.first[:-1] == p.second[:-1] for p in pairs) > 2_000
