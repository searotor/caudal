"""Identifier and value validation (SPEC 7.1, 7.4; PRE-T2, PRE-T3, PRE-T4)."""

from __future__ import annotations

import re
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.prices.types import ProviderError
from app.prices.validate import (
    check_price,
    clean_text,
    from_float32,
    isin_check_digit_ok,
    loads_json,
    valid_symbol,
    valid_ticker,
)

SYMBOL = re.compile(r"[A-Za-z0-9._-]{1,40}")
TICKER = re.compile(r"[A-Z0-9.^=-]{1,20}")


def test_isin_check_digit() -> None:
    assert isin_check_digit_ok("QZFIC0000014")  # invented demo ISIN
    assert isin_check_digit_ok("US0378331005")  # public ISO 6166 example
    assert not isin_check_digit_ok("US0378331006")
    assert not isin_check_digit_ok("us0378331005")
    assert not isin_check_digit_ok("QZFIC000001")


@given(st.text(max_size=60))
def test_symbol_rule_matches_spec_regex(text: str) -> None:
    assert valid_symbol(text) == (SYMBOL.fullmatch(text) is not None)


@given(st.text(max_size=30))
def test_ticker_rule_matches_spec_regex(text: str) -> None:
    assert valid_ticker(text) == (TICKER.fullmatch(text) is not None)


@pytest.mark.parametrize(
    "bad",
    ["../x", "a/b", "a b", "x" * 41, "", "a%2Fb", "a?b", "http://x", "a\nb", "ü"],
)
def test_symbol_rejects_path_and_url_tricks(bad: str) -> None:
    assert not valid_symbol(bad)


@pytest.mark.parametrize("text", ["NaN", "Infinity", "-Infinity", "1e5", "1E-3", "1.5e2"])
def test_json_rejects_nan_infinity_and_exponents(text: str) -> None:
    with pytest.raises(ProviderError):
        loads_json(f'{{"close": {text}}}')


def test_json_decimals_are_exact() -> None:
    assert loads_json('{"p": 10.1234}') == {"p": Decimal("10.1234")}


@pytest.mark.parametrize("value", [Decimal(0), Decimal("-1"), Decimal("NaN"), Decimal("1E+16")])
def test_check_price_rejects(value: Decimal) -> None:
    with pytest.raises(ProviderError):
        check_price(value)


def test_from_float32_recovers_published_digits() -> None:
    assert from_float32(Decimal("62.664100646972656")) == Decimal("62.6641")
    assert from_float32(Decimal("195.88999938964844")) == Decimal("195.89")
    assert from_float32(Decimal("62.6641")) == Decimal("62.6641")  # not float32: unchanged
    assert from_float32(Decimal("64.5")) == Decimal("64.5")


def test_clean_text_strips_controls_and_truncates() -> None:
    assert clean_text("Fondo\u202e <b>x</b>\x00\n") == "Fondo <b>x</b>"
    assert clean_text("a" * 500) == "a" * 120
    assert clean_text(5) is None
