"""Securities transfers of several legs over HTTP (SPEC 6.8.9-6.8.13, criteria T9, T10, T12, T13).

Invented funds and amounts. Today is 2026-06-22. One account holds fund E (30 units bought for
900.00); on 06-09 it switches all of it (1500.00) into F (1000.00) and G (500.00), which land in
a second account of the same institution.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.auth.modes import Mode
from app.core.calc import Calculator
from app.core.types import MovementType as T
from app.db import models as m
from app.db.models import MovementOrigin
from app.db.repository import SqlLedgerRepository
from tests.api.conftest import Harness, build_harness

TODAY = date(2026, 6, 22)
JSON = {"Accept": "application/json"}
SENTINEL = "ZQX-sentinel-fund"
CENTINEL_VALUE = "1234.5600"


@pytest.fixture(params=[Mode.INGRESS, Mode.STANDALONE], ids=["ingress", "standalone"])
def h(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", request.param, app_options={"today": lambda: TODAY})
    yield harness
    harness.services.engine.dispose()


@dataclass
class Book:
    a: int
    b: int
    e: int
    buy: int
    out: int
    f_in: int
    g_in: int

    @property
    def key(self) -> str:
        return f"one_to_many:{self.out}:{self.f_in},{self.g_in}"


def get(h: Harness, path: str, *, who: str = "admin", status: int = 200) -> Any:
    response = h.call(who, "GET", path, headers=dict(JSON))
    assert response.status_code == status, (path, response.status_code, response.text)
    return response.json()


def post(h: Harness, path: str, body: Any = None, *, who: str = "admin", status: int = 200) -> Any:
    response = h.call(who, "POST", path, json_body=body or {}, headers=dict(JSON))
    assert response.status_code == status, (path, response.status_code, response.text)
    return response.json()


def _move(
    s: Any,
    account: int,
    instrument: int,
    kind: T,
    on: str,
    units: str,
    *,
    amount: str = "0",
    value: str | None = None,
) -> int:
    row = m.Movement(
        account_id=account,
        instrument_id=instrument,
        type=kind,
        trade_date=date.fromisoformat(on),
        units=Decimal(units),
        amount=Decimal(amount),
        transfer_value=None if value is None else Decimal(value),
        currency="EUR",
        origin=MovementOrigin.MANUAL,
    )
    s.add(row)
    s.flush()
    return int(row.id)


def seed(h: Harness, *, first: str = "1000.00", second: str = "500.00") -> Book:
    with h.services.factory.begin() as s:
        institution = m.Institution(name="Invented Bank")
        s.add(institution)
        s.flush()
        accounts = [
            m.Account(
                institution_id=institution.id,
                name=name,
                type=m.AccountType.FUND_ACCOUNT,
                currency="EUR",
                cash_tracking=False,
                counts_as_liquidity=False,
            )
            for name in ("Funds A", "Funds B")
        ]
        funds = [
            m.Instrument(
                other_code=f"QZ-{letter}",
                name=f"{SENTINEL} {letter}",
                kind="fund",
                asset_class="equity",
                currency="EUR",
            )
            for letter in "EFG"
        ]
        s.add_all([*accounts, *funds])
        s.flush()
        a, b = accounts[0].id, accounts[1].id
        e, f, g = (x.id for x in funds)
        buy = _move(s, a, e, T.BUY, "2025-01-10", "30", amount="-900.00")
        out = _move(s, a, e, T.TRANSFER_OUT, "2026-06-09", "-30", value="1500.00")
        f_in = _move(s, b, f, T.TRANSFER_IN, "2026-06-11", "10", value=first)
        g_in = _move(s, b, g, T.TRANSFER_IN, "2026-06-11", "5", value=second)
    return Book(a, b, e, buy, out, f_in, g_in)


def candidates(h: Harness, section: str = "proposals", who: str = "admin") -> Any:
    return get(h, f"/transfers/candidates?kind=security&section={section}", who=who)


def cost_of_b(h: Harness, book: Book) -> Decimal:
    ledger = SqlLedgerRepository(h.services.factory).load(TODAY, frozenset({book.b}))
    calc = Calculator(ledger)
    total = Decimal(0)
    for account, instrument in sorted({(x.account_id, x.instrument_id) for x in ledger.movements}):
        if account == book.b and instrument is not None:
            total += sum((x.cost_base for x in calc.lots(account, instrument, TODAY)), Decimal(0))
    return total


def audit_rows(h: Harness) -> list[tuple[str, dict[str, Any]]]:
    with h.services.factory() as s:
        return [
            (a.action, json.loads(a.detail or "{}"))
            for a in s.scalars(select(m.AuditLog).order_by(m.AuditLog.id))
            if a.action.startswith("match.")
        ]


# ------------------------------------------------------------------ T9


def test_apply_undo_restore_dismiss(h: Harness) -> None:
    book = seed(h)
    data = candidates(h)
    assert data["rows"] == [] and data["total"] == 1 and data["counts"]["proposals"] == 1
    [group] = data["groups"]
    assert group["key_text"] == book.key and group["quality"] == "exact"
    assert not group["doubtful"] and group["total"] == "1500.0000"
    assert [x["weight_pct"] for x in group["many"]] == ["66.67", "33.33"]
    assert group["single"]["ref_text"] == str(book.out)

    body = {"key": book.key, "signature": "0" * 16}
    assert post(h, "/transfers/groups/apply", body, status=409)["error"] == "E_MATCH_STALE"
    body = {"key": book.key, "ack": 0, "signature": group["signature"]}
    match_id = post(h, "/transfers/groups/apply", body)["id"]
    again = post(h, "/transfers/groups/apply", {"key": book.key}, status=409)
    assert again["error"] == "E_MATCH_NOT_ELIGIBLE"
    assert candidates(h)["groups"] == []
    [applied] = candidates(h, "applied")["groups"]
    assert applied["match_id"] == match_id and applied["origin"] == "screen"
    assert [x["movement_id"] for x in applied["many"]] == [book.f_in, book.g_in]
    linked = {x["id"]: x["linked"] for x in get(h, "/movements")["items"]}
    assert linked[book.out] and linked[book.f_in] and linked[book.g_in] and not linked[book.buy]
    assert cost_of_b(h, book) == Decimal("900")  # the cost of E travels to F and G

    post(h, f"/transfers/matches/{match_id}/undo")
    assert cost_of_b(h, book) != Decimal("900")
    assert candidates(h)["groups"] == []  # undone stays dismissed
    [dismissed] = candidates(h, "dismissed")["groups"]
    assert dismissed["many"] == [] and dismissed["single"]["movement_id"] == book.out
    post(h, f"/transfers/matches/{dismissed['match_id']}/restore")
    assert len(candidates(h)["groups"]) == 1

    first = post(h, "/transfers/groups/dismiss", {"key": book.key})["id"]
    assert post(h, "/transfers/groups/dismiss", {"key": book.key})["id"] == first
    assert candidates(h)["groups"] == []
    # the other kinds are not affected by the new one
    for kind in ("all", "transfer", "charge"):
        assert get(h, f"/transfers/candidates?kind={kind}&section=dismissed")["kind"] == kind
    assert [a for a, _d in audit_rows(h)] == [
        "match.apply",
        "match.undo",
        "match.restore",
        "match.dismiss",
    ]


def test_a_pair_from_the_screen_is_a_group_of_one_leg(h: Harness) -> None:
    book = seed(h, first="1500.00", second="70.00")
    [group] = candidates(h)["groups"]
    assert group["key_text"] == f"one_to_many:{book.out}:{book.f_in}"
    match_id = post(h, "/transfers/groups/apply", {"key": group["key_text"]})["id"]
    with h.services.factory() as s:
        row = s.get(m.MovementMatch, match_id)
        leg = s.get(m.Movement, book.f_in)
        assert row is not None and row.kind is m.MatchKind.SECURITY_TRANSFER
        assert leg is not None and leg.transfer_peer_id is None
    as_group = cost_of_b(h, book)
    post(h, f"/transfers/matches/{match_id}/undo")
    post(h, "/transfers/pair", {"first_id": book.out, "second_id": book.f_in})
    assert cost_of_b(h, book) == as_group


def test_compose_and_a_doubtful_group_needs_ack(h: Harness) -> None:
    book = seed(h, second="450.00")  # 3.33 % short: no proposal
    assert candidates(h)["groups"] == []
    data = get(h, f"/transfers/groups/compose?single={book.out}")
    assert data["shape"] == "one_to_many" and data["max_legs"] == 12
    assert {x["movement_id"] for x in data["candidates"]} == {book.f_in, book.g_in}
    body: dict[str, Any] = {"key": book.key}
    assert post(h, "/transfers/groups/apply", body, status=400)["error"] == "E_GROUP_NEEDS_ACK"
    post(h, "/transfers/groups/apply", {**body, "ack": 1})
    [applied] = candidates(h, "applied")["groups"]
    assert applied["quality"] == "manual" and applied["doubtful"]
    assert applied["residual"] == "-50.0000" and applied["residual_pct"] == "3.3333"
    missing = get(h, "/transfers/groups/compose?single=999999", status=409)
    assert missing["error"] == "E_MATCH_NOT_ELIGIBLE"


def test_mismatch_and_invalid_codes(h: Harness) -> None:
    book = seed(h, second="200.00")  # 20 % short
    body = {"key": book.key, "ack": 1}
    assert post(h, "/transfers/groups/apply", body, status=409)["error"] == "E_GROUP_MISMATCH"
    wrong = {"key": f"one_to_many:{book.f_in}:{book.g_in}", "ack": 1}  # two entries
    assert post(h, "/transfers/groups/apply", wrong, status=409)["error"] == "E_GROUP_INVALID"


# ------------------------------------------------------------------ T10 and manual values


def test_the_legs_are_protected(h: Harness) -> None:
    book = seed(h)
    post(h, "/transfers/groups/apply", {"key": book.key})
    with h.services.factory() as s:
        mv = s.get(m.Movement, book.f_in)
        assert mv is not None
        base: dict[str, Any] = {
            "account_id": mv.account_id,
            "type": "transfer_in",
            "trade_date": "2026-06-11",
            "instrument_id": mv.instrument_id,
            "units": "10",
        }
    path = f"/movements/{book.f_in}"
    post(h, path, {**base, "price": "7", "description": "renamed"})  # keeps transfer_value
    with h.services.factory() as s:
        kept = s.get(m.Movement, book.f_in)
        assert kept is not None and kept.transfer_value == Decimal("1000")
    for change in (
        {"units": "11"},
        {"trade_date": "2026-06-12"},
        {"instrument_id": book.e},
        {"account_id": book.a},
        {"currency": "USD"},
        {"transfer_value": "999.00"},
        {"transfer_value": None},
        {"cost_override": "5"},
    ):
        answer = post(h, path, {**base, **change}, status=409)
        assert answer["error"] == "E_MOVEMENT_HAS_MATCH", change
    assert post(h, f"{path}/delete", status=409)["error"] == "E_MOVEMENT_HAS_MATCH"
    pair = {"first_id": book.out, "second_id": book.f_in}
    assert post(h, "/transfers/pair", pair, status=409)["error"] == "E_MOVEMENT_HAS_MATCH"
    with h.services.factory() as s:
        [leg] = [x for x in s.scalars(select(m.MovementMatchLeg)) if x.movement_id == book.f_in]
        assert leg.weight == Decimal("1000")  # a new price does not change the split


def test_transfer_value_in_manual_entry(h: Harness) -> None:
    book = seed(h)
    body: dict[str, Any] = {
        "account_id": book.a,
        "type": "buy",
        "trade_date": "2026-06-01",
        "instrument_id": book.e,
        "units": "1",
        "amount": "-10",
        "transfer_value": "10",
    }
    assert post(h, "/movements", body, status=400)["field"] == "transfer_value"
    body |= {"type": "transfer_in", "amount": "0"}
    for bad in ("0", "0.001", "1000000000000.01", "-1"):
        answer = post(h, "/movements", {**body, "transfer_value": bad}, status=400)
        assert answer["field"] == "transfer_value", bad
    created = post(h, "/movements", body, status=201)["id"]
    items = {x["id"]: x for x in get(h, "/movements")["items"]}
    assert items[created]["transfer_value"] == "10.0000"
    post(h, f"/movements/{created}", {**body, "transfer_value": None})
    items = {x["id"]: x for x in get(h, "/movements")["items"]}
    assert items[created]["transfer_value"] is None


# ------------------------------------------------------------------ T12


def test_levels_and_csrf(h: Harness) -> None:
    book = seed(h)
    body = {"key": book.key}
    for path in (
        f"/transfers/groups/compose?single={book.out}",
        "/import/1/groups/compose?single=1",
    ):
        for who in ("viewer", "guest"):
            assert get(h, path, who=who, status=403)["error"] == "E_FORBIDDEN"
    for path in ("/transfers/groups/apply", "/transfers/groups/dismiss"):
        for who in ("viewer", "guest"):
            assert post(h, path, body, who=who, status=403)["error"] == "E_FORBIDDEN"
        refused = h.call("admin", "POST", path, json_body=body, csrf=False, headers=dict(JSON))
        assert refused.status_code == 403
    assert candidates(h, who="viewer")["total"] == 1
    assert candidates(h)["total"] == 1  # nothing was applied
    get(h, "/transfers/candidates?kind=security", who="guest", status=403)


@pytest.mark.parametrize(
    "key",
    [
        "SECRETKEY",
        "one_to_many:1:1",
        "one_to_many:1:2,2",
        "many_to_one:1:2",
        "one_to_many:1:" + ",".join(str(i) for i in range(2, 15)),
        "one_to_many:1:" + ",".join("9" * 15 for _ in range(12)) + "," * 250,
        "one_to_many:s1r1:s1r2",  # rows of a preview are not stored movements
    ],
)
def test_a_malformed_key_is_400_without_echo(h: Harness, key: str) -> None:
    for path in ("/transfers/groups/apply", "/transfers/groups/dismiss"):
        response = h.call("admin", "POST", path, json_body={"key": key}, headers=dict(JSON))
        assert response.status_code == 400, response.text
        assert response.json()["error"] in ("E_BODY_INVALID", "E_RANGE")
        assert key not in response.text
    extra = {"key": "one_to_many:1:2", "value": "1"}
    assert post(h, "/transfers/groups/apply", extra, status=400)["error"] == "E_VALIDATION"


# ------------------------------------------------------------------ T13


def test_no_values_or_names_in_logs_audit_or_errors(
    h: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    book = seed(h, first=CENTINEL_VALUE, second="265.44")
    with caplog.at_level(logging.DEBUG):
        match_id = post(h, "/transfers/groups/apply", {"key": book.key})["id"]
        post(h, f"/transfers/matches/{match_id}/undo")
        [dismissed] = candidates(h, "dismissed")["groups"]
        post(h, f"/transfers/matches/{dismissed['match_id']}/restore")
        post(h, "/transfers/groups/dismiss", {"key": book.key})
        refused = post(h, "/transfers/groups/apply", {"key": "one_to_many:5:5"}, status=400)
    rows = audit_rows(h)
    assert [a for a, _d in rows] == ["match.apply", "match.undo", "match.restore", "match.dismiss"]
    keys = {"kind", "shape", "quality", "legs", "movement_ids", "origin", "batch_id"}
    for _action, detail in rows:
        assert set(detail) == keys and detail["kind"] == "security_transfer"
    text = caplog.text + json.dumps(rows) + json.dumps(refused)
    for secret in (SENTINEL, "1234.56", "265.44", "1500"):
        assert secret not in text, secret
