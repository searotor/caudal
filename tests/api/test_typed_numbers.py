"""Numbers typed by hand: the server takes canonical text only, so a figure with thousands
separators that the browser did not convert is refused, never stored as something else
(1.0.0rc6). Invented data only."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.api.routes.profiles_routes import _check_texts
from app.auth.modes import Mode
from app.core.numbers import NumberError, parse_decimal
from app.db import models as m
from tests.api.conftest import Harness, build_harness
from tests.api.test_checks_and_attention import book, page
from tests.api.test_loan_previews import JSON, get, post

GROUPED = ["1.234,56", "1,234.56", "500,4156", "1.234.567", "1,234,567"]


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield harness
    harness.services.engine.dispose()


def _refused(h: Harness, path: str, body: dict[str, Any]) -> list[str]:
    response = h.call("admin", "POST", path, json_body=body, headers=dict(JSON))
    assert response.status_code == 400, (path, body, response.text)
    return list(response.json().get("fields", []))


@pytest.mark.parametrize("text", GROUPED)
def test_the_number_parser_refuses_separators(text: str) -> None:
    with pytest.raises(NumberError):
        parse_decimal(text)
    assert parse_decimal("1.234") == Decimal("1.234")  # canonical: a decimal point


@pytest.mark.parametrize("text", GROUPED)
def test_the_forms_refuse_separators_and_name_the_field(h: Harness, text: str) -> None:
    ids = book(h)
    today = h.services.today().isoformat()
    check = f"/accounts/{ids['broker']}/check"
    name = f"i{ids['fund']}"
    assert _refused(h, check, {"as_of": today, "units": {name: text}}) == [f"units.{name}"]
    assert _refused(h, check, {"as_of": today, "cash": text}) == ["cash"]
    movement = {
        "account_id": ids["cash"],
        "type": "contribution",
        "trade_date": today,
        "amount": text,
        "currency": "EUR",
    }
    assert "amount" in _refused(h, "/movements", movement)
    with h.services.factory() as session:
        assert session.scalars(select(m.PositionSnapshot)).all() == []


def test_a_key_that_is_not_an_instrument_is_not_echoed(h: Harness) -> None:
    ids = book(h)
    body = {"as_of": h.services.today().isoformat(), "units": {"<x>": "1"}}
    assert _refused(h, f"/accounts/{ids['broker']}/check", body) == ["units"]


def test_a_check_by_hand_is_explained_without_a_file(h: Harness) -> None:
    ids = book(h)
    done = post(
        h,
        f"/accounts/{ids['broker']}/check",
        {"as_of": h.services.today().isoformat(), "units": {f"i{ids['fund']}": "9"}},
    )
    assert get(h, f"/reconciliation/{done['id']}")["manual"] is True
    text = page(h, f"/reconciliation/{done['id']}")
    assert "Lo que has escrito no coincide" in text  # the household reads Spanish
    assert "deshaz la importación" not in text
    assert f"/accounts/{ids['broker']}" in text


def test_personal_data_is_reported_once_per_field() -> None:
    problems = [
        ("E_COM_PERSONAL_DATA", "meta.yaml:institution (iban)"),
        ("E_COM_PERSONAL_DATA", "meta.yaml:institution (digits)"),
        ("E_COM_PERSONAL_DATA", "profile.yaml:description (email)"),
        ("E_COM_MATCH_SELF", "match"),
    ]
    texts, fields = _check_texts(problems, str)
    assert fields == ["institution"]
    assert len(texts) == 3
    assert texts[0].startswith("Institution: it seems to contain an IBAN, a long number.")
    assert "E_COM_PERSONAL_DATA: meta.yaml:institution (digits)" in texts[0]
    assert texts[1].startswith("Profile, description: it seems to contain an e-mail address.")
