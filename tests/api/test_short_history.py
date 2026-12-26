"""Periods that start before the first movement of an account (0.1.0.dev14): they say so instead
of repeating «since the start». Invented data only."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.auth.modes import Mode
from tests.api.conftest import build_harness
from tests.api.test_loan_previews import post


def test_a_young_account_does_not_repeat_its_figures(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "data", Mode.STANDALONE)
    inst = post(h, "/institutions", {"name": "Invented Bank"}, status=201)["id"]
    account = post(h, "/accounts", {"institution_id": inst, "name": "Savings", "type": "savings",
                                    "currency": "EUR"}, status=201)["id"]  # fmt: skip
    opened = datetime.now(UTC).date() - timedelta(days=100)
    for on, amount in ((opened, "1000"), (opened + timedelta(days=50), "5")):
        body = {"account_id": account, "type": "contribution", "trade_date": on.isoformat(),
                "amount": amount, "currency": "EUR", "description": "Invented"}  # fmt: skip
        post(h, "/movements", body, status=201)
    page = h.call("admin", "GET", f"/accounts/{account}").text
    assert page.count('muted">No hay historial suficiente') == 3  # 6 months, 12 months, 5 years
    summary = h.call("admin", "GET", "/").text
    assert "en el periodo" in summary  # the XIRR of less than a year is not annualised
    shown = opened.strftime("%d/%m/%Y")
    assert shown in page or opened.isoformat() in page
    h.services.engine.dispose()
