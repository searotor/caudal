from __future__ import annotations

from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from sqlalchemy.dialects import sqlite

from app.db.types import DecimalText, utc_now_text

DIALECT = sqlite.dialect()
T4 = DecimalText(4)


def bind(t: DecimalText, v: Any) -> str | None:
    return t.process_bind_param(v, DIALECT)


def test_format() -> None:
    assert bind(T4, Decimal("-1234.5")) == "-1234.5000"
    assert bind(T4, Decimal("1E+2")) == "100.0000"
    assert bind(T4, None) is None
    assert bind(T4, Decimal("-0.00001")) == "0.0000"
    assert bind(DecimalText(8), Decimal("0.123456785")) == "0.12345678"  # half-even
    assert bind(DecimalText(8), Decimal("0.123456775")) == "0.12345678"


@pytest.mark.parametrize(
    "bad",
    [Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-Infinity")],
)
def test_rejects_non_finite(bad: Decimal) -> None:
    with pytest.raises(ValueError, match="non-finite"):
        bind(T4, bad)


@pytest.mark.parametrize("bad", [1.5, 1, "1.0", True, b"1"])
def test_rejects_non_decimal(bad: object) -> None:
    with pytest.raises(TypeError):
        bind(T4, bad)


def test_range() -> None:
    assert bind(T4, Decimal("999999999999999.9999")) == "999999999999999.9999"
    for bad in ("1000000000000000", "-1000000000000000", "999999999999999.99996", "1E+30"):
        with pytest.raises(ValueError, match="out of range"):
            bind(T4, Decimal(bad))


def test_read() -> None:
    assert T4.process_result_value("12.3400", DIALECT) == Decimal("12.3400")
    assert T4.process_result_value(None, DIALECT) is None
    with pytest.raises(ValueError, match="non-finite"):
        T4.process_result_value("NaN", DIALECT)


@given(
    st.decimals(
        min_value=Decimal("-999999999999999"),
        max_value=Decimal("999999999999999"),
        allow_nan=False,
        allow_infinity=False,
        places=8,
    ),
    st.sampled_from([0, 2, 4, 8, 10]),
)
def test_roundtrip_matches_quantize(value: Decimal, scale: int) -> None:
    t = DecimalText(scale)
    try:
        stored = bind(t, value)
    except ValueError:  # only when rounding reaches 10^15
        assert abs(value) > Decimal("999999999999998")
        return
    assert stored is not None
    back = t.process_result_value(stored, DIALECT)
    assert back == value.quantize(Decimal(1).scaleb(-scale), rounding=ROUND_HALF_EVEN)
    assert "E" not in stored
    assert len(stored.partition(".")[2]) == scale


def test_decimal_roundtrip_through_database(factory: Any) -> None:
    from datetime import date

    from app.db import models as m

    with factory.begin() as s:
        s.add(
            m.FxRate(
                currency="USD",
                on_date=date(2024, 1, 2),
                per_eur=Decimal("1.0856"),
                source=m.FxSource.ECB,
            )
        )
    with factory() as s:
        row = s.get(m.FxRate, ("USD", date(2024, 1, 2)))
        assert row is not None
        assert row.per_eur == Decimal("1.0856000000")
        raw = s.connection().exec_driver_sql("SELECT per_eur, typeof(per_eur) FROM fx_rate").one()
        assert tuple(raw) == ("1.0856000000", "text")


def test_utc_now_text() -> None:
    ts = utc_now_text()
    assert ts.endswith("Z")
    assert len(ts) == 24
    assert ts[10] == "T"
