"""Regressions of the first security audit of 1.0.0rc3. Invented data only."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from sqlalchemy import func, select

from app.api.config import AppConfig
from app.auth.modes import Mode
from app.core.types import SYSTEM_ACTOR
from app.db import models as m
from app.wealth import withholding
from tests.api.conftest import Harness, build_harness
from tests.api.test_category_suggestions import _book, _stored
from tests.api.test_checks_and_attention import book
from tests.api.test_interest_withholding import account, interest, move
from tests.api.test_loan_previews import JSON, get, post


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield harness
    harness.services.engine.dispose()


# ---------------------------------------------------------------- the interest list


def listed(h: Harness, year: int = 2025) -> dict[int, dict[str, Any]]:
    return {e["id"]: e for e in get(h, f"/interest/list?year={year}")["entries"]}


def test_the_choices_are_the_nearest_charges_within_the_window(h: Harness) -> None:
    a = account(h)
    first = interest(h, a, "2025-06-15", "100")
    second = interest(h, a, "2025-06-16", "100")
    on = date(2025, 6, 15)
    days = {n: move(h, a, "withdrawal", (on + timedelta(days=n)).isoformat(), "-50")
            for n in (-32, -31, -3, 3, 31, 33)}  # fmt: skip
    # nearest first; the same distance keeps the order of the book; 31 days is the limit
    assert [c["id"] for c in listed(h)[first]["choices"]] == [
        days[-3], days[3], days[-31], days[31],
    ]  # fmt: skip
    post(h, f"/interest/links/{first}", {"charge_id": days[3]})
    found = listed(h)
    assert days[3] in [c["id"] for c in found[first]["choices"]]  # its own stays
    assert days[3] not in [c["id"] for c in found[second]["choices"]]
    many = [move(h, a, "withdrawal", "2025-06-15", "-1") for _ in range(20)]
    assert [c["id"] for c in listed(h)[first]["choices"]] == many[:15]


def test_the_list_is_computed_again_only_after_a_write_of_data(h: Harness) -> None:
    a = account(h)
    interest(h, a, "2025-06-15", "100")
    service = h.services.deposits
    with patch.object(service, "_interest_list", wraps=service._interest_list) as build:
        for _ in range(3):
            assert h.call("viewer", "GET", "/interest/list?year=2025").status_code == 200
        h.clients["anon"].post(
            "/login",
            json={"username": "nobody", "password": "x" * 14},
            headers={"X-CSRF-Token": h.services.csrf.issue("anonymous")},
        )
        listed(h)
        assert build.call_count == 1
        move(h, a, "withdrawal", "2025-06-16", "-19")
        listed(h)
        assert build.call_count == 2
    kept = service.interest_entries(SYSTEM_ACTOR, h.services.secret, 2025)
    with pytest.raises(TypeError):
        kept["entries"][0]["id"] = 0  # type: ignore[index]


# ---------------------------------------------------------------- bank figures


def test_figures_replaced_on_the_same_day_leave_their_audit_rows(h: Harness) -> None:
    ids = book(h)
    body = {"as_of": h.services.today().isoformat(), "cash": "10"}
    post(h, f"/accounts/{ids['cash']}/check", body)
    post(h, f"/accounts/{ids['cash']}/check", {**body, "cash": "11"})
    with h.services.factory() as session:
        n = session.scalar(
            select(func.count())
            .select_from(m.AuditLog)
            .where(m.AuditLog.action == "declared_position.delete")
        )
        kept = session.scalar(select(func.count()).select_from(m.DeclaredPosition))
    assert (n, kept) == (1, 1)


# ---------------------------------------------------------------- hostile input


@pytest.mark.parametrize(
    "body",
    [
        {"units": {"i\u00b2": "1"}},
        {"units": {"i" + "9" * 5000: "1"}},
        {"units": {"i\u0661": "1"}},
        {"units": {"i1": "\u0661"}},
        {"cash": "\u0661\u0662"},
    ],
)
def test_odd_digits_in_the_bank_figures_are_refused(h: Harness, body: dict[str, Any]) -> None:
    ids = book(h)
    path = f"/accounts/{ids['broker']}/check"
    post(h, path, {"as_of": "2026-01-01", **body}, status=400)


def tax(**more: Any) -> dict[str, Any]:
    return {"kind": "interest", "effective_from": "2026-01-01",
            "brackets": [{"from_amount": "0", "rate_pct": "19"}], **more}  # fmt: skip


@pytest.mark.parametrize(
    "body",
    [
        tax(brackets=[{"from_amount": "0", "rate_pct": "1"},
                      {"from_amount": "99999999999999999.99", "rate_pct": "100"}]),
        tax(effective_from="1899-12-31"),
        tax(effective_from="2201-01-01"),
    ],
)  # fmt: skip
def test_a_rule_out_of_range_is_refused(h: Harness, body: dict[str, Any]) -> None:
    post(h, "/settings", {"default_country": "ES"})
    assert post(h, "/settings/taxes", body, status=400)["error"] == "E_VALIDATION"


def test_the_rules_have_a_total_limit(h: Harness) -> None:
    post(h, "/settings", {"default_country": "ES"})
    assert withholding.RULES_MAX == 200
    with h.services.factory() as session:  # the migration already brings some
        seeded = withholding._schedule_count(session)
    with patch.object(withholding, "RULES_MAX", seeded + 2):
        post(h, "/settings/taxes", tax(effective_from="2023-01-01"))
        post(h, "/settings/taxes", tax())
        post(h, "/settings/taxes", tax(effective_from="2025-01-01"))
        refused = post(h, "/settings/taxes", tax(effective_from="2024-01-01"), status=400)
        assert refused["error"] == "E_TAX_RULES_MAX"
        post(h, "/settings/taxes", tax())  # replacing one is not another one


def test_a_deposit_amount_out_of_the_column_is_refused(h: Harness) -> None:
    a = account(h)
    opened = move(h, a, "withdrawal", "2025-06-15", "-1000")
    body = {"movement_id": opened, "term_months": 3, "gross_interest": "99999999999999999.99"}
    post(h, "/deposits", body, status=400)


@pytest.mark.parametrize("path", ["category", "rule"])
def test_huge_ids_in_the_review_are_refused(h: Harness, path: str) -> None:
    post(h, f"/movements/review/1/{path}", {"category_id": 2**70}, status=400)


# ---------------------------------------------------------------- accepted as proposed


@pytest.mark.parametrize("claim", [True, False])
def test_the_server_decides_whether_the_suggestion_was_taken(h: Harness, claim: bool) -> None:
    _account, category, pending = _book(h)
    other_pending = _book_row(h, "Unrelated words here")
    body: dict[str, Any] = {"category_id": category}
    if claim:  # the client says it was proposed: there is nothing proposed for this one
        post(h, f"/movements/review/{other_pending}/category", {**body, "suggested": category})
        assert _stored(h, other_pending)[2] is False
    else:  # and a client that says nothing does not hide that it was
        post(h, f"/movements/review/{pending}/category", body)
        assert _stored(h, pending)[2] is True


def _book_row(h: Harness, text: str) -> int:
    with h.services.factory() as session:
        account_id = session.scalar(select(m.Account.id))
    body = {"account_id": account_id, "type": "withdrawal", "trade_date": "2025-03-04",
            "amount": "-7", "description": text}  # fmt: skip
    return int(post(h, "/movements", body, status=201)["id"])


# ---------------------------------------------------------------- copies and keys


def test_the_total_deletion_reports_a_copy_it_could_not_remove(h: Harness, tmp_path: Path) -> None:
    root = h.services.paths.root
    (root / "snapshot").mkdir()
    (root / "snapshot" / "caudal.db").write_bytes(b"x")
    post(h, "/settings/wipe", {"confirmation": "confirm"})
    assert not (root / "snapshot" / "caudal.db").exists()
    (root / "snapshot").rmdir()
    (root / "snapshot").symlink_to(tmp_path)
    response = h.call("admin", "POST", "/settings/wipe", json_body={"confirmation": "confirm"},
                      headers=dict(JSON))  # fmt: skip
    assert (response.status_code, response.json()["error"]) == (409, "E_WIPE_COPIES")


@pytest.mark.parametrize(
    ("options", "env", "expected"),
    [
        ('{"admins": []}', {}, False),
        ('{"admins": [], "accept_new_keys": true}', {}, True),
        ('{"admins": []}', {"CAUDAL_ACCEPT_NEW_KEYS": "true"}, True),
    ],
)
def test_new_keys_are_accepted_only_when_asked(
    tmp_path: Path, options: str, env: dict[str, str], expected: bool
) -> None:
    (tmp_path / "options.json").write_text(options)
    env = {"CAUDAL_DATA_DIR": str(tmp_path), "SUPERVISOR_TOKEN": "t", **env}
    assert AppConfig.from_env(env).accept_new_keys is expected
