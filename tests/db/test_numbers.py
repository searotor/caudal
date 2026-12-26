from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.core.numbers import NumberError, parse_decimal, parse_scaled

BAD = [
    "",
    " 1",
    "1 ",
    "1\n",
    "NaN",
    "nan",
    "sNaN",
    "Infinity",
    "-Inf",
    "inf",
    "1e5",
    "1E999999999",
    "1_000",
    "1,5",
    ".5",
    "5.",
    "+",
    "-",
    "--1",
    "0x10",
    "\u0661\u0662",  # Arabic-Indic digits
    "\uff11",  # fullwidth one
    "1" * 19,
    "1." + "1" * 13,
    "1" * 5000,
    "1.2.3",
]


@pytest.mark.parametrize("text", BAD)
def test_rejects_hostile_input(text: str) -> None:
    with pytest.raises(NumberError) as info:
        parse_decimal(text)
    assert info.value.code == "E_NUMBER"
    assert text not in str(info.value) or text == ""


def test_non_string_rejected() -> None:
    with pytest.raises(NumberError):
        parse_decimal(1.5)  # type: ignore[arg-type]


def test_limits_accepted() -> None:
    assert parse_decimal("9" * 18) == Decimal("9" * 18)
    assert parse_decimal("0." + "1" * 12) == Decimal("0." + "1" * 12)
    assert parse_decimal("-0") == Decimal(0)
    assert str(parse_decimal("-0.0")) == "0.0"  # no negative zero


@given(
    st.integers(min_value=0, max_value=10**18 - 1),
    st.integers(min_value=0, max_value=10**12 - 1),
    st.sampled_from(["", "+", "-"]),
)
def test_roundtrip(int_part: int, frac: int, sign: str) -> None:
    text = f"{sign}{int_part}.{frac:012d}"
    value = parse_decimal(text)
    assert value == Decimal(text) or value.is_zero()
    assert value.is_finite()


@given(st.text(max_size=60))
def test_never_raises_anything_else(text: str) -> None:
    try:
        value = parse_decimal(text)
    except NumberError:
        return
    assert value.is_finite()
    assert text.strip() == text


def test_scaled_rules() -> None:
    assert parse_scaled("1.5000", 4) == Decimal("1.5000")
    assert parse_scaled("1.50000", 4) == Decimal("1.50000")  # trailing zeros are harmless
    with pytest.raises(NumberError) as e1:
        parse_scaled("1.00001", 4)
    assert e1.value.code == "E_SCALE"
    with pytest.raises(NumberError) as e2:
        parse_scaled("1000000000000000", 4)
    assert e2.value.code == "E_RANGE"
    assert parse_scaled("999999999999999.9999", 4) == Decimal("999999999999999.9999")
