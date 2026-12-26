"""«Always do this»: the part of a text that equal movements share. Invented texts."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.core.categorize import MAX_RULE_VALUE_CHARS, general_rule_text
from app.core.textnorm import normalize_text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Gimnasio Zanahoria", ("equals", "gimnasio zanahoria")),
        ("Gimnasio  Zanahoria 123456", ("starts_with", "gimnasio zanahoria")),
        ("REF99881 gimnasio zanahoria", ("contains", "gimnasio zanahoria")),
        ("12/03 cine quimera 4455 ab", ("contains", "cine quimera")),
        ("123 456", None),
        ("ab 1234", None),
        ("", None),
        (None, None),
    ],
)
def test_the_longest_run_without_numbers(
    text: str | None, expected: tuple[str, str] | None
) -> None:
    assert general_rule_text(text) == expected


@settings(max_examples=400, deadline=None)
@given(st.text(max_size=1500))
def test_the_value_is_normalized_bounded_and_found_in_its_text(text: str) -> None:
    found = general_rule_text(text)
    if found is None:
        return
    op, value = found
    full = normalize_text(text[:1000])
    assert value
    assert len(value) <= MAX_RULE_VALUE_CHARS
    assert normalize_text(value) == value
    assert {"equals": full == value, "starts_with": full.startswith(value)}.get(op, value in full)
