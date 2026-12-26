"""Loan links prefer the concept of the installments already linked (0.1.0.dev12). Invented."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.auth.modes import Mode
from tests.api.conftest import Harness, build_harness
from tests.api.test_loan_previews import get, post, terms


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield harness
    harness.services.engine.dispose()


def test_a_charge_with_the_known_concept_is_proposed_among_similar_payments(h: Harness) -> None:
    inst = post(h, "/institutions", {"name": "Invented Bank"}, status=201)["id"]
    account = post(h, "/accounts", {"institution_id": inst, "name": "Current", "type": "current",
                                    "currency": "EUR"}, status=201)["id"]  # fmt: skip
    loan = post(h, "/loans", terms(h, charge_account_id=account), status=201)["id"]
    dues = get(h, f"/loans/{loan}/schedule.json")["installments"]
    first, second = dues[0], dues[1]

    def charge(on: str, amount: str, memo: str) -> int:
        body = {"account_id": account, "type": "withdrawal", "trade_date": on,
                "amount": amount, "currency": "EUR", "description": memo}  # fmt: skip
        return int(post(h, "/movements", body, status=201)["id"])

    paid = "-" + first["payment"]
    charge(first["due"], paid, "RECIBO PRESTAMO INVENTADO 0001")
    day = second["due"]
    near = str(date.fromisoformat(day) + timedelta(days=2))
    right = charge(day, paid, "RECIBO PRESTAMO INVENTADO 0001")
    charge(near, paid, "Pago con tarjeta inventada")
    window = f"from={first['due']}&to={second['due']}"
    found = get(h, f"/loans/links?{window}")
    assert found["counts"]["proposals"] == 1 and found["counts"]["ambiguous"] == 1
    row = found["rows"][0]
    key = {k: row[k] for k in ("loan_id", "kind", "seq", "movement_id")}
    post(h, "/loans/links/apply", {"links": [key]})
    again = get(h, f"/loans/links?{window}")
    assert again["counts"]["ambiguous"] == 0 and again["counts"]["proposals"] == 1
    assert again["rows"][0]["movement_id"] == right
