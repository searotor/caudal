"""A missing exchange rate or an unexpected fault never leaves the whole application unreadable."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest

from app.auth.modes import Mode
from app.core.calc.model import FxMissing
from app.db import models as m
from app.imports import reconciliation
from tests.api.conftest import Harness, build_harness
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures

HTML = {"Accept": "text/html"}
TODAY = date(2026, 6, 30)


@pytest.fixture(scope="module")
def demo(baseline: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Harness]:  # noqa: F811
    h = build_harness(
        tmp_path_factory.mktemp("fx-pages") / "data",
        Mode.INGRESS,
        db_source=baseline.root / "caudal.db",
        app_options={"today": lambda: TODAY},
    )
    with h.services.factory.begin() as s:  # a cash statement balance, like an imported one
        account = s.query(m.Account).filter(m.Account.cash_tracking.is_(True)).first()
        assert account is not None
        s.add(m.PositionSnapshot(account_id=account.id, as_of=date(2026, 6, 1), complete=True))
    yield h
    h.services.engine.dispose()


def _no_rate(*_a: Any, **_k: Any) -> Any:
    raise FxMissing("USD")


def test_summary_and_accounts_open_when_a_reconciliation_lacks_a_rate(
    demo: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reconciliation, "run_reconcile", _no_rate)
    demo.services.invalidate_cache() if hasattr(demo.services, "invalidate_cache") else None
    for path in ("/", "/accounts", "/reconciliation"):
        r = demo.call("admin", "GET", path, headers=HTML)
        assert r.status_code == 200, (path, r.text[:300])
    page = demo.call("admin", "GET", "/reconciliation", headers=HTML).text
    assert "Falta un tipo de cambio" in page or "Exchange rate missing" in page


def test_a_missing_rate_anywhere_is_a_readable_page(
    demo: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reconciliation.Reconciler, "overview", _no_rate)
    r = demo.call("admin", "GET", "/reconciliation", headers=HTML)
    assert r.status_code == 409 and r.headers["content-type"].startswith("text/html")
    assert "content-disposition" not in r.headers
    assert "E_FX_MISSING" in r.text
    r = demo.call("admin", "GET", "/reconciliation", headers={"Accept": "application/json"})
    assert r.status_code == 409 and r.json()["error"] == "E_FX_MISSING"


def test_an_unexpected_fault_is_a_page_with_a_way_out(
    demo: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: Any, **_k: Any) -> Any:
        raise RuntimeError("invented fault")

    monkeypatch.setattr(reconciliation.Reconciler, "overview", boom)
    r = demo.call("admin", "GET", "/reconciliation", headers=HTML)
    assert r.status_code == 500 and r.headers["content-type"].startswith("text/html")
    assert "content-disposition" not in r.headers
    assert "/import" in r.text and "invented fault" not in r.text
    assert r.headers["x-correlation-id"] in r.text
    r = demo.call("admin", "GET", "/reconciliation", headers={"Accept": "application/json"})
    assert r.status_code == 500 and r.json()["error"] == "E_INTERNAL"
