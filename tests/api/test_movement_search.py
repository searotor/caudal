"""Text search in Movements (0.1.0.dev11). Invented movements."""

from __future__ import annotations

from decimal import Decimal
from urllib.parse import quote

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.api.routes.movements import search_amount
from app.core.textnorm import search_fold
from tests.api.conftest import Harness
from tests.api.test_flows import book, get, post  # noqa: F401 - fixture

ROWS = [
    ("2025-03-02", "-12.40", "Farmacia Inventada", None),
    ("2025-03-05", "-1234.56", "Recibo seguro hogar", "Aseguradora Ficticia"),
    ("2025-03-09", "1234.56", "Devolucion", "ÁNGELA DE PRUEBA"),
    ("2025-03-11", "-30.00", "Cafe 100% arabica", None),
]


@pytest.fixture
def stored(harness: Harness, book: dict[str, int]) -> dict[str, int]:  # noqa: F811
    for day, amount, concept, party in ROWS:
        kind = "withdrawal" if amount.startswith("-") else "contribution"
        r = post(harness, "admin", "/movements", {
            "account_id": book["acc"], "type": kind, "trade_date": day, "amount": amount,
            "description": concept, "counterparty": party,
        })  # fmt: skip
        assert r.status_code == 201, r.text
    return book


def found(h: Harness, text: str, extra: str = "") -> list[str]:
    r = get(h, "viewer", f"/movements?search={quote(text)}{extra}")
    assert r.status_code == 200, r.text
    return sorted(str(x["description"]) for x in r.json()["items"])


def test_search_ignores_case_and_accents_and_reads_the_counterparty(
    harness: Harness, stored: dict[str, int]
) -> None:
    assert found(harness, "FARMACIA") == ["Farmacia Inventada"]
    assert found(harness, "fármacia") == ["Farmacia Inventada"]
    assert found(harness, "angela") == ["Devolucion"]  # in the counterparty
    assert found(harness, "ficticia") == ["Recibo seguro hogar"]
    assert found(harness, "100%") == ["Cafe 100% arabica"]  # % is literal, not a wildcard
    assert found(harness, "_") == []
    assert found(harness, "nada parecido") == []


def test_search_by_amount_and_with_other_filters(harness: Harness, stored: dict[str, int]) -> None:
    both = ["Devolucion", "Recibo seguro hogar"]
    assert found(harness, "1.234,56") == both  # either sign
    assert found(harness, "1234.56") == both
    assert found(harness, "12,4") == ["Farmacia Inventada"]
    assert found(harness, "1234,56", "&type=withdrawal") == ["Recibo seguro hogar"]
    assert found(harness, "a", "&date_from=2025-03-06") == ["Cafe 100% arabica", "Devolucion"]


def test_a_long_search_is_refused(harness: Harness, stored: dict[str, int]) -> None:
    r = get(harness, "viewer", "/movements?search=" + "x" * 101)
    assert r.status_code == 400


def test_the_page_keeps_the_search(harness: Harness, stored: dict[str, int]) -> None:
    r = harness.call("viewer", "GET", "/movements?search=seguro")
    assert r.status_code == 200
    assert 'name="search"' in r.text and 'value="seguro"' in r.text


def test_search_amount() -> None:
    assert search_amount("25") == Decimal(25)
    assert search_amount("-25,50 €") == Decimal("25.50")
    assert search_amount("1.000") == Decimal(1000)
    assert search_amount("1.5") == Decimal("1.5")
    assert search_amount("1,234.5") == Decimal("1234.5")
    for text in ("", "abc", "1.2.3", "1,2,3", "1e5", "12.34567"):
        assert search_amount(text) is None


@given(st.text(max_size=100))
def test_the_fold_and_the_amount_never_fail(text: str) -> None:
    folded = search_fold(text)
    assert folded == search_fold(folded)
    search_amount(text)
