"""The functions that group movements by their text: which ones agree, on any text, and the keys
already stored, which can never change. Invented texts."""

from __future__ import annotations

import hashlib
import hmac

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.cashflow.keys import cp_key, text_key, text_key_before, text_words
from app.core.suggest import significant_words
from app.core.textnorm import normalize_text

SECRET = b"an invented key of the test suite"

# Any character, and also words that repeat, with references, accents and odd spaces, so that
# two texts often say the same in a different way.
_ANY = st.text(alphabet=st.characters(codec="utf-8"), max_size=60)
_PIECE = st.sampled_from(
    ["Recibo", "RECIBO", "Café", "cafe\u0301", "Straße", "STRASSE", "ﬁn", "fin", "İ", "한국",
     "4411", "REF12345", "12", "a", "_", "-", ".", "x" * 30, "x" * 25, "Ａ１", "²", "\u0345"]
)  # fmt: skip
_SPACE = st.sampled_from([" ", "  ", "\u00a0", "\t", "\u202f", ""])
_MADE = st.lists(st.tuples(_PIECE, _SPACE), max_size=8).map(lambda x: "".join(a + b for a, b in x))
TEXT = st.none() | _MADE | _ANY


@pytest.mark.parametrize(
    ("found", "stored"),
    [
        # HMAC-SHA256(key, field + NUL + text), computed with `openssl dgst -sha256 -hmac`
        (
            cp_key(SECRET, "  GIMNASIO\u00a0Inventado 12 "),
            "c3256f66f2c0f8d40d6670a8da6d4bccd32af7bcf77af0651a4cb23a3dcfffcc",
        ),
        (
            cp_key(SECRET, "Recibo gimnasio inventado 99", field="desc"),
            "3d76cf5405c689c01616745f29e8d7c0b7d513fc6da5f49565f5f6584ae4418c",
        ),
        (
            text_key(SECRET, "Gimnasio INVENTADO 1001", "Recibo"),
            "9936893f6731c4adde9843ebb254f2c8a0b1f6f2f8d9840a747beeaf4aa9ce25",
        ),
        (
            text_key(SECRET, "4411", "RECIBO CAFETERÍA Luna REF12345"),
            "a743eff574d6817020d31d8e0d20d3ac1fc64aa2e80a66ef063696a16d0eff35",
        ),
    ],
)
def test_stored_keys_do_not_change(found: str | None, stored: str) -> None:
    assert found == stored


@settings(max_examples=2_000, deadline=None)
@given(TEXT, TEXT)
def test_the_words_of_a_group_are_those_of_the_payee_or_else_of_the_concept(
    party: str | None, concept: str | None
) -> None:
    """The proposals of the forecast, their names and the suggestions wrote this rule each on its
    own, and `text_key` hashed it: `text_words` says the same as all of them."""
    words = significant_words(party) or significant_words(concept)
    assert text_words(party, concept) == words
    message = b"text\x00" + normalize_text(" ".join(words)).encode()
    expected = hmac.new(SECRET, message, hashlib.sha256).hexdigest() if words else None
    assert text_key(SECRET, party, concept) == expected


@settings(max_examples=2_000, deadline=None)
@given(TEXT, TEXT)
@example("Recibo gimnasio 4411", "RECIBO  gimnasio 99")
@example("Café", "cafe\u0301")
def test_same_words_and_same_key_are_the_same_thing(one: str | None, two: str | None) -> None:
    """The suggestions group by the words and the forecast by the key: they are the same groups."""
    same_words = text_words(None, one) == text_words(None, two)
    assert same_words == (text_key(SECRET, None, one) == text_key(SECRET, None, two))


def test_the_other_groupings_are_not_the_same() -> None:
    """Why `cp_key` stays apart: it keeps the numbers and the accents."""
    one, two = "Recibo café 4411", "Recibo cafe 99"
    assert text_key(SECRET, None, one) == text_key(SECRET, None, two)
    assert cp_key(SECRET, one, field="desc") != cp_key(SECRET, two, field="desc")


@pytest.mark.parametrize(
    "text",
    [
        "Recibo Aguas Inventadas Nº Recibo {} Ref. Mandato ZX000999",
        "Recibo Aguas Inventadas Nº Recibo: {}, referencia mandato ZX000999",
        "RECIBO AGUAS INVENTADAS N.º de recibo {} MANDATO ZX000999",
        "Recibo Aguas Inventadas Núm. factura {}",
        "Aguas Inventadas receipt no {} mandate ZX000999",
        "Aguas Inventadas invoice number {}",
    ],
)
def test_the_letters_of_a_receipt_number_do_not_tell_a_bill_apart(text: str) -> None:
    """The bank writes another number in each bill, with a group of letters that changes too."""
    months = [text.format(x) for x in ("0012 4410 BBKQ", "0012 5820 CCMR", "0013 0077 DDPLT 9")]
    assert len({text_key(SECRET, None, x) for x in months}) == 1
    assert len({text_key(SECRET, x, "RECIBO") for x in months}) == 1
    assert len({text_key_before(SECRET, None, x) for x in months}) == 3
    other = text.format("0012 4410 BBKQ").replace("Aguas", "Luces").replace("AGUAS", "LUCES")
    assert text_key(SECRET, None, other) != text_key(SECRET, None, months[0])


@pytest.mark.parametrize(
    "text",
    [
        "Mercado Ejemplo compra tarjeta",
        "No recibo la revista Inventada",  # no number after it: it says something else
        "Recibo Gimnasio Inventado 0099",
        "Transferencia recibida de Ana Muestra",
    ],
)
def test_other_texts_keep_their_key(text: str) -> None:
    assert text_key(SECRET, None, text) == text_key_before(SECRET, None, text)


@pytest.mark.parametrize("start", ["Transferencia", "Compra tarjeta", "Cuota", "Abono", "Bizum"])
def test_a_kind_of_operation_is_not_the_name_of_a_company(start: str) -> None:
    a = text_key(SECRET, None, f"{start} Nº factura AB12 Taller Demo")
    assert a != text_key(SECRET, None, f"{start} Nº factura CD34 Dentista Muestra")
    assert a == text_key(SECRET, None, f"{start} Nº factura EF56 Taller Demo")
