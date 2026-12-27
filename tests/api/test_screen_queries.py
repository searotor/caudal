"""The screens compute only what they show and do not ask the database for the same thing again
and again, with the same figures as before (1.1.0). Invented data only."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import event

from app.auth.modes import Mode
from app.core.calc.model import Tolerances
from app.core.types import SYSTEM_ACTOR, Actor, Role
from app.db import models as m
from app.prices.settings import reconciliation_tolerances
from app.wealth import deposits as deposits_module
from tests.api.conftest import Harness, build_harness
from tests.api.test_cash_account_interest import account, move
from tests.api.test_checks_and_attention import book
from tests.api.test_deposits import book as deposit_book
from tests.api.test_loan_previews import get, post

TODAY = date(2025, 12, 15)


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(
        tmp_path / "data", Mode.STANDALONE, app_options={"today": lambda: TODAY}
    )
    yield harness
    harness.services.engine.dispose()


@contextmanager
def statements(h: Harness) -> Iterator[Counter[str]]:
    ran: Counter[str] = Counter()

    def count(_c: Any, _cur: Any, statement: str, *_: Any) -> None:
        if statement.startswith("SELECT"):
            ran[statement] += 1

    event.listen(h.services.engine, "before_cursor_execute", count)
    try:
        yield ran
    finally:
        event.remove(h.services.engine, "before_cursor_execute", count)


def contribution(h: Harness, account_id: int, on: str, amount: str) -> None:
    body = {"account_id": account_id, "type": "contribution", "trade_date": on, "amount": amount,
            "currency": "EUR", "description": "Invented entry"}  # fmt: skip
    post(h, "/movements", body, status=201)


def shown(h: Harness, path: str = "/accounts") -> dict[int, dict[str, Any]]:
    keys = ("value", "cost", "unrealized", "twr_ytd")
    data = get(h, path)
    rows = data["accounts"] if path == "/accounts" else [
        a for section in data["sections"] for a in section["accounts"]
    ]  # fmt: skip
    return {a["id"]: {k: a[k] for k in keys} for a in rows}


# ---------------------------------------------------------------- the list of accounts


def test_the_accounts_are_listed_without_the_summary_and_with_its_figures(h: Harness) -> None:
    ids = book(h)
    with patch.object(h.services.summary, "_compute", side_effect=AssertionError("the Summary")):
        listed = shown(h)
        bank = get(h, "/accounts")["accounts"][0]["institution_id"]
        assert shown(h, f"/institutions/{bank}") == listed
    summary = get(h, "/")
    assert listed == {int(i): found for i, found in summary["accounts"].items()}
    # 500.00 paid in; 10 units bought at 100.00 (cost 1000) with a cash of -1000 in the account
    assert Decimal(listed[ids["cash"]]["value"]) == 500
    assert Decimal(listed[ids["broker"]]["cost"]) == 0
    assert get(h, "/accounts")["currency"] == summary["currency"] == "EUR"


def test_the_list_of_accounts_changes_with_a_write(h: Harness) -> None:
    ids = book(h)
    assert Decimal(shown(h)[ids["cash"]]["value"]) == 500
    contribution(h, ids["cash"], "2025-12-01", "25")
    assert Decimal(shown(h)[ids["cash"]]["value"]) == 525
    with h.services.factory.begin() as session:  # a write that no route announces
        session.query(m.Movement).filter_by(amount=Decimal(25)).update({"amount": Decimal(40)})
    assert Decimal(shown(h)[ids["cash"]]["value"]) == 540


def test_the_queries_of_the_list_do_not_grow_with_the_accounts(h: Harness) -> None:
    account(h, "first")
    get(h, "/accounts")  # the first visit also writes the version and the daily values
    counts = []
    for more in (0, 6):
        for n in range(more):
            account(h, f"other {n}")
        h.services.data_changed()
        with statements(h) as ran:
            assert len(get(h, "/accounts")["accounts"]) == 1 + more
        counts.append(ran.total())
    assert counts[0] == counts[1]


def test_the_accounts_keep_their_level(h: Harness) -> None:
    book(h)
    assert h.call("anon", "GET", "/accounts").status_code in (302, 303, 401)
    with pytest.raises(PermissionError):
        h.services.summary.engine(Actor(kind="user", id="guest", role=Role.GUEST))


# ---------------------------------------------------------------- the interest of a year


def test_the_interest_of_a_year_is_analysed_once_until_a_write(h: Harness) -> None:
    a = account(h)
    move(h, a, "contribution", "2025-06-15", "100", "income.interest")
    with patch.object(deposits_module, "_analyse", wraps=deposits_module._analyse) as analyse:

        def years() -> list[int]:
            return sorted(call.args[1] for call in analyse.call_args_list)

        for _ in range(2):
            assert get(h, "/")["interest"]["total"] == "100.00"
            assert get(h, "/interest?year=2025")["total"] == "100.00"
            assert len(get(h, "/interest/list?year=2025")["entries"]) == 1
        assert years() == [2024, 2025]  # the Summary also checks the year before
        with h.services.factory.begin() as session:
            session.query(m.Movement).update({"amount": Decimal(30)})
        assert get(h, "/interest?year=2025")["total"] == "30.00"
        assert get(h, "/")["interest"]["total"] == "30.00"
        assert years() == [2024, 2024, 2025, 2025]


def test_the_deposits_waiting_are_the_proposals_of_their_page(h: Harness) -> None:
    ids = deposit_book(h)
    service = h.services.deposits
    assert service.pending_closes(SYSTEM_ACTOR) == 0
    body = {"movement_id": ids["open"], "term_months": 3}
    deposit = post(h, "/deposits", body, status=201)["id"]
    assert service.pending_closes(SYSTEM_ACTOR) == len(get(h, "/deposits")["proposals"]) == 1
    assert get(h, "/")["attention"]["deposits"] == 1
    post(h, f"/deposits/{deposit}/close", {"movement_id": ids["close"]})
    assert service.pending_closes(SYSTEM_ACTOR) == len(get(h, "/deposits")["proposals"]) == 0
    with pytest.raises(PermissionError):
        service.pending_closes(Actor(kind="user", id="guest", role=Role.GUEST))


# ---------------------------------------------------------------- settings


def test_the_tolerances_are_read_with_one_query(h: Harness) -> None:
    factory = h.services.factory
    with factory() as session:
        assert reconciliation_tolerances(session) == Tolerances()
    with factory.begin() as session:
        session.add(m.Setting(key="tolerance_cash", value='"0.05"'))
        session.add(m.Setting(key="tolerance_units", value='"-1"'))  # not valid: the default
    with factory() as session, statements(h) as ran:
        found = reconciliation_tolerances(session)
    assert found == Tolerances(cash=Decimal("0.05"))
    assert ran.total() == 1
