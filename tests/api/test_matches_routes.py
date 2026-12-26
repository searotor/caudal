"""Possible transfers: the routes of SPEC 9 / 6.6.4 (levels, CSRF, closed errors, audit).

Invented data. Today is 2026-06-22. Book: two current accounts (A, B) and a fund account F
without cash. A -100.00 on 06-10 and B +100.00 on 06-11 are a transfer; F buys 50.00 on 06-12 and
A pays 50.00 on 06-13: a charge that links the cash to A (`link`).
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

from app.api.errors import status_for
from app.auth.modes import Mode
from app.core.types import MovementType as T
from app.db import models as m
from app.db.models import MovementOrigin
from tests.api.conftest import Harness, build_harness

TODAY = date(2026, 6, 22)
JSON = {"Accept": "application/json"}
SENTINEL = "ZQX-sentinel-desc"


@pytest.fixture(params=[Mode.INGRESS, Mode.STANDALONE], ids=["ingress", "standalone"])
def h(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", request.param, app_options={"today": lambda: TODAY})
    yield harness
    harness.services.engine.dispose()


@dataclass
class Book:
    a: int
    b: int
    fund: int
    ins: int
    out: int  # A -100.00
    inn: int  # B +100.00
    buy: int  # F buy -50.00
    line: int  # A -50.00


def get(h: Harness, who: str, path: str, **kw: Any) -> Any:
    return h.call(who, "GET", path, headers={**JSON, **kw.pop("headers", {})}, **kw)


def post(h: Harness, who: str, path: str, body: Any = None, **kw: Any) -> Any:
    return h.call(who, "POST", path, json_body={} if body is None else body, headers=JSON, **kw)


def add_move(
    s: Any,
    account: int,
    kind: T,
    on: str,
    amount: str,
    *,
    instrument: int | None = None,
    units: str | None = None,
    description: str | None = None,
) -> int:
    row = m.Movement(
        account_id=account,
        instrument_id=instrument,
        type=kind,
        trade_date=date.fromisoformat(on),
        amount=Decimal(amount),
        units=None if units is None else Decimal(units),
        currency="EUR",
        origin=MovementOrigin.MANUAL,
        description=description,
    )
    s.add(row)
    s.flush()
    return int(row.id)


def account(inst: int, name: str, *, cash: bool, kind: m.AccountType) -> m.Account:
    return m.Account(
        institution_id=inst,
        name=name,
        type=kind,
        currency="EUR",
        cash_tracking=cash,
        counts_as_liquidity=cash,
        track_cashflow=cash,
    )


@pytest.fixture
def book(h: Harness) -> Book:
    with h.services.factory.begin() as s:
        inst = m.Institution(name="Banco Inventado")
        s.add(inst)
        s.flush()
        a = account(inst.id, "Corriente A", cash=True, kind=m.AccountType.CURRENT)
        b = account(inst.id, "Corriente B", cash=True, kind=m.AccountType.CURRENT)
        f = account(inst.id, "Fondos", cash=False, kind=m.AccountType.FUND_ACCOUNT)
        ins = m.Instrument(
            name="Fondo Inventado",
            kind="fund",
            asset_class="equity",
            currency="EUR",
            isin="QZ0000000017",
        )
        s.add_all([a, b, f, ins])
        s.flush()
        out = add_move(s, a.id, T.WITHDRAWAL, "2026-06-10", "-100.00", description=SENTINEL)
        inn = add_move(s, b.id, T.CONTRIBUTION, "2026-06-11", "100.00")
        buy = add_move(s, f.id, T.BUY, "2026-06-12", "-50.00", instrument=ins.id, units="5")
        line = add_move(s, a.id, T.WITHDRAWAL, "2026-06-13", "-50.00")
        book = Book(a.id, b.id, f.id, ins.id, out, inn, buy, line)
    h.services.summary.invalidate()
    return book


def tkey(b: Book) -> str:
    return f"transfer:m{b.out}:m{b.inn}"


def ckey(b: Book) -> str:
    return f"charge:m{b.buy}:m{b.line}"


def movement(h: Harness, movement_id: int) -> m.Movement | None:
    with h.services.factory() as s:
        row = s.get(m.Movement, movement_id)
        if row is not None:
            s.expunge(row)
        return row


def audit_rows(h: Harness, prefix: str = "match.") -> list[m.AuditLog]:
    with h.services.factory() as s:
        rows = list(
            s.scalars(
                select(m.AuditLog)
                .where(m.AuditLog.action.like(prefix + "%"))
                .order_by(m.AuditLog.id)
            )
        )
        s.expunge_all()
        return rows


# ------------------------------------------------------------------------------- reading


def test_proposals_and_view_keys(h: Harness, book: Book) -> None:
    r = get(h, "viewer", "/transfers/candidates")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["section"] == "proposals" and data["kind"] == "all"
    assert (data["start"], data["end"]) == ("2025-06-22", "2026-06-22")
    assert data["counts"] == {"proposals": 2, "ambiguous": 0, "applied": 0, "dismissed": 0}
    assert data["total"] == 2 and data["truncated"] is False and data["page"] == 1
    assert "accounts" in data["lookups"]
    by_kind = {row["kind"]: row for row in data["rows"]}
    t, c = by_kind["transfer"], by_kind["charge"]
    assert t["key_text"] == tkey(book) and t["action"] is None and t["days"] == 1
    assert t["key"] == {"kind": "transfer", "first": f"m{book.out}", "second": f"m{book.inn}"}
    assert t["first"]["movement_id"] == book.out and t["first"]["amount"] == "-100.0000"
    assert t["first"]["account_id"] == book.a and t["second"]["account_id"] == book.b
    assert t["match_id"] is None and t["created_at"] is None
    assert c["key_text"] == ckey(book) and c["action"] == "link" and c["days"] == 1
    assert c["first"]["instrument_id"] == book.ins
    only = get(h, "viewer", "/transfers/candidates?kind=charge").json()
    assert [row["kind"] for row in only["rows"]] == ["charge"]
    assert only["counts"]["proposals"] == 1  # the counts follow the kind filter


def test_window_and_query_validation(h: Harness, book: Book) -> None:
    base = "/transfers/candidates"
    narrow = get(h, "viewer", f"{base}?from=2026-06-01&to=2026-06-11").json()
    assert [row["kind"] for row in narrow["rows"]] == ["transfer"]  # the charge starts on 06-12
    for query in (
        "from=2026-06-11&to=2026-06-10",
        "from=1990-01-01&to=2026-01-02",  # more than 30 years (SCAN_TOTAL_MAX_DAYS)
    ):
        r = get(h, "viewer", f"{base}?{query}")
        assert r.status_code == 400 and r.json()["error"] == "E_SCAN_RANGE", query
    for query in ("section=bogus", "kind=bogus", "page=0", "page=10001", "from=nope", "x=1"):
        r = get(h, "viewer", f"{base}?{query}")
        assert r.status_code == 400, query
    assert get(h, "viewer", f"{base}?section=applied&page=3").status_code == 200


def test_fragment_and_page_render(h: Harness, book: Book) -> None:
    page = h.call("admin", "GET", "/transfers/candidates")
    assert page.status_code == 200, page.text[:300]
    assert "<html" in page.text and "matches-table" in page.text
    fragment = h.call("viewer", "GET", "/transfers/candidates", headers={"HX-Request": "true"})
    assert fragment.status_code == 200
    assert "<html" not in fragment.text and "matches-table" in fragment.text
    assert "/transfers/candidates/apply" in h.call("admin", "GET", "/transfers/candidates").text
    assert "/transfers/candidates/apply" not in fragment.text  # a viewer sees no buttons


# ------------------------------------------------------------------------------- levels


def test_levels_and_csrf(h: Harness, book: Book) -> None:
    for who in ("guest", "anon"):
        for headers in ({}, {"HX-Request": "true"}):
            r = get(h, who, "/transfers/candidates", headers=headers)
            assert r.status_code in (401, 403), (who, headers)
            assert SENTINEL not in r.text
    assert (
        get(h, "guest", "/transfers/candidates").content
        == get(h, "guest", "/transfers/candidates?section=applied").content
    )
    writes = [
        ("/transfers/candidates/apply", {"key": tkey(book)}),
        ("/transfers/candidates/dismiss", {"key": tkey(book)}),
        ("/transfers/matches/1/undo", {}),
        ("/transfers/matches/1/restore", {}),
        ("/transfers/candidates/apply-many", {"all_safe": True}),
        ("/transfers/matches/undo-many", {"ids": [1]}),
    ]
    for path, body in writes:
        for who in ("viewer", "guest", "anon"):
            r = post(h, who, path, body)
            assert r.status_code in (401, 403), (who, path)
        r = post(h, "admin", path, body, csrf=False)
        assert r.status_code == 403, path
    assert movement(h, book.out).transfer_peer_id is None  # type: ignore[union-attr]
    assert audit_rows(h) == []


def test_malformed_keys_are_400(h: Harness, book: Book) -> None:
    bad = [
        "",
        "transfer",
        "transfer:m1",
        "transfer:m1:m1",
        "pair:m1:m2",
        "transfer:m1:x2",
        "transfer:r0.1:m2;drop",
        "charge:r0.1:r0.2",  # a charge always has a stored side
        "transfer:m" + "9" * 40 + ":m2",
        " transfer:m1:m2 extra",
    ]
    for key in bad:
        for path in ("/transfers/candidates/apply", "/transfers/candidates/dismiss"):
            r = post(
                h,
                "admin",
                path,
                {"key": key, "action": "ignore"} if "apply" in path else {"key": key},
            )
            assert r.status_code == 400, (key, path, r.text)
    for body in (
        {},
        {"key": tkey(book), "extra": 1},
        {"key": 5},
        {"key": tkey(book), "action": "link"},  # a transfer has no action
        {"key": ckey(book)},  # a charge needs the action the user saw
        {"key": ckey(book), "action": "other"},
    ):
        r = post(h, "admin", "/transfers/candidates/apply", body)
        assert r.status_code == 400, body
    assert audit_rows(h) == []


# ------------------------------------------------------------------------------- writing


def test_apply_transfer_undo_restore_cycle(h: Harness, book: Book) -> None:
    r = post(h, "admin", "/transfers/candidates/apply", {"key": tkey(book)})
    assert r.status_code == 200, r.text
    match_id = r.json()["id"]
    out, inn = movement(h, book.out), movement(h, book.inn)
    assert out is not None and inn is not None
    assert (out.type, inn.type) == (T.TRANSFER_OUT, T.TRANSFER_IN)
    assert out.transfer_peer_id == book.inn and inn.transfer_peer_id == book.out
    applied = get(h, "viewer", "/transfers/candidates?section=applied").json()
    assert applied["total"] == 1 and applied["rows"][0]["match_id"] == match_id
    assert applied["rows"][0]["origin"] == "screen" and applied["rows"][0]["created_at"]
    assert get(h, "viewer", "/transfers/candidates").json()["counts"]["proposals"] == 1
    # the movements list marks both legs and the protection answers 409
    items = {i["id"]: i for i in get(h, "viewer", "/movements").json()["items"]}
    assert items[book.out]["match_id"] == match_id and items[book.inn]["match_id"] == match_id
    assert items[book.out]["linked"] is True and items[book.inn]["linked"] is True
    assert items[book.line]["match_id"] is None and items[book.line]["linked"] is False
    r = post(h, "admin", "/transfers/candidates/apply", {"key": tkey(book)})
    assert r.status_code == 409 and r.json()["error"] in ("E_MATCH_NOT_ELIGIBLE", "E_MATCH_STALE")
    # undo: the legs are as they were and the pair is dismissed
    r = post(h, "admin", f"/transfers/matches/{match_id}/undo")
    assert r.status_code == 200, r.text
    dismissed_id = r.json()["id"]
    out = movement(h, book.out)
    assert out is not None and out.type is T.WITHDRAWAL and out.transfer_peer_id is None
    assert get(h, "viewer", "/transfers/candidates?section=dismissed").json()["total"] == 1
    r = post(h, "admin", f"/transfers/matches/{match_id}/undo")
    assert r.status_code == 404 and r.json()["error"] == "E_MATCH_NOT_FOUND"
    assert get(h, "viewer", "/transfers/candidates").json()["counts"]["proposals"] == 1
    # restore proposes it again, once
    assert post(h, "admin", f"/transfers/matches/{dismissed_id}/restore").status_code == 200
    assert get(h, "viewer", "/transfers/candidates").json()["counts"]["proposals"] == 2
    r = post(h, "admin", f"/transfers/matches/{dismissed_id}/restore")
    assert r.status_code == 404 and r.json()["error"] == "E_MATCH_NOT_FOUND"
    assert post(h, "admin", "/transfers/matches/99999/undo").status_code == 404
    assert post(h, "admin", f"/transfers/matches/{match_id}/restore").status_code == 404


def test_unpair_of_an_applied_pair_is_409(h: Harness, book: Book) -> None:
    # Needs `ManualMovements.unpair` to call `MatchService.guard` (SPEC 6.6.5).
    assert post(h, "admin", "/transfers/candidates/apply", {"key": tkey(book)}).status_code == 200
    r = post(h, "admin", f"/transfers/{book.out}/unpair")
    assert r.status_code == 409 and r.json()["error"] == "E_MOVEMENT_HAS_MATCH"
    out = movement(h, book.out)
    assert out is not None and out.transfer_peer_id == book.inn


def test_apply_charge_checks_the_action_the_user_saw(h: Harness, book: Book) -> None:
    r = post(h, "admin", "/transfers/candidates/apply", {"key": ckey(book), "action": "ignore"})
    assert r.status_code == 409 and r.json()["error"] == "E_MATCH_STALE"
    assert movement(h, book.line) is not None  # nothing was written
    r = post(h, "admin", "/transfers/candidates/apply", {"key": ckey(book), "action": "link"})
    assert r.status_code == 200, r.text
    assert movement(h, book.line) is None  # the statement line is absorbed
    buy = movement(h, book.buy)
    assert buy is not None and buy.cash_account_id == book.a
    row = get(h, "viewer", "/transfers/candidates?section=applied&kind=charge").json()["rows"][0]
    assert row["action"] == "link" and row["key_text"].startswith("charge:")
    # undo gives the line back and clears the link
    r = post(h, "admin", f"/transfers/matches/{row['match_id']}/undo")
    assert r.status_code == 200, r.text
    assert movement(h, book.line) is not None
    buy = movement(h, book.buy)
    assert buy is not None and buy.cash_account_id is None


def test_dismiss_is_idempotent_and_hides_the_pair(h: Harness, book: Book) -> None:
    first = post(h, "admin", "/transfers/candidates/dismiss", {"key": tkey(book)})
    again = post(h, "admin", "/transfers/candidates/dismiss", {"key": tkey(book)})
    assert first.status_code == again.status_code == 200
    assert first.json()["id"] == again.json()["id"]
    listing = get(h, "viewer", "/transfers/candidates").json()
    assert [row["kind"] for row in listing["rows"]] == ["charge"]
    shown = get(h, "viewer", "/transfers/candidates?section=dismissed").json()
    assert shown["total"] == 1 and shown["rows"][0]["match_id"] == first.json()["id"]
    # a pair that is not a candidate cannot be dismissed
    r = post(
        h, "admin", "/transfers/candidates/dismiss", {"key": f"transfer:m{book.out}:m{book.line}"}
    )
    assert r.status_code in (404, 409)


def test_audit_has_ids_only_and_logs_are_clean(
    h: Harness, book: Book, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    match_id = post(h, "admin", "/transfers/candidates/apply", {"key": tkey(book)}).json()["id"]
    dismissed = post(h, "admin", f"/transfers/matches/{match_id}/undo").json()["id"]
    post(h, "admin", f"/transfers/matches/{dismissed}/restore")
    post(h, "admin", "/transfers/candidates/dismiss", {"key": ckey(book)})
    rows = audit_rows(h)
    assert [r.action for r in rows if r.action.startswith("match.")] == [
        "match.apply",
        "match.undo",
        "match.restore",
        "match.dismiss",
    ]
    for row in rows:
        assert row.object_type == "movement_match"
        detail = json.loads(row.detail or "{}")
        assert set(detail) == {"kind", "action", "movement_ids", "origin", "batch_id"}
        assert detail["origin"] == "screen" and detail["batch_id"] is None
        assert all(isinstance(i, int) for i in detail["movement_ids"])
    everything = " ".join((r.detail or "") for r in audit_rows(h, "")) + " ".join(
        rec.getMessage() for rec in caplog.records
    )
    for secret in (SENTINEL, "100.00", "Banco Inventado", "Corriente"):
        assert secret not in everything, secret


# ------------------------------------------------------------------------------- imports


def test_conflict_codes_are_409_and_unknown_match_404() -> None:
    for code in (
        "E_MATCH_STALE",
        "E_MATCH_NOT_ELIGIBLE",
        "E_MOVEMENT_HAS_MATCH",
        "E_BATCH_HAS_MATCHES",
    ):
        assert status_for(code) == 409
    assert status_for("E_MATCH_NOT_FOUND") == 404
    assert status_for("E_SCAN_RANGE") == 400


def test_resolve_match_fields_are_validated(h: Harness, book: Book) -> None:
    path = "/import/99999/resolve"
    for field in ("accept_match", "dismiss_match", "revoke_match"):
        r = post(h, "admin", path, {field: ["transfer:r0.1:r0.2"]})
        assert r.status_code == 404 and r.json()["error"] == "E_BATCH_NOT_FOUND", field
        for bad in (["nonsense"], ["charge:r0.1:r0.2"], "transfer:m1:m2", ["transfer:m1:m1"]):
            r = post(h, "admin", path, {field: bad})
            assert r.status_code == 400, (field, bad)
        r = post(h, "admin", path, {field: ["transfer:m1:m2"] * 501})
        assert r.status_code == 400, field
    r = post(h, "admin", path, {"accept_all_matches": "maybe"})
    assert r.status_code == 400
    r = post(h, "admin", path, {"accept_all_matches": True})
    assert r.status_code == 404
    assert post(h, "viewer", path, {"accept_all_matches": True}).status_code in (401, 403)


def test_the_screen_scans_once_per_request(
    h: Harness, book: Book, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.imports import matches

    calls: list[int] = []
    real = matches.scan

    def counting(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(matches, "scan", counting)
    for section in ("proposals", "ambiguous", "applied", "dismissed"):
        calls.clear()
        r = get(h, "viewer", f"/transfers/candidates?section={section}")
        assert r.status_code == 200
        assert len(calls) == 1, section
        r = get(
            h, "viewer", f"/transfers/candidates?section={section}", headers={"HX-Request": "true"}
        )
        assert len(calls) == 2, section


# ------------------------------------------------------------- windows past the default year


def _older_pairs(h: Harness, book: Book) -> None:
    """Two invented transfers between A and B outside the default year: 2024 and 2021."""
    with h.services.factory.begin() as s:
        add_move(s, book.a, T.WITHDRAWAL, "2024-01-10", "-70.00")
        add_move(s, book.b, T.CONTRIBUTION, "2024-01-11", "70.00")
        add_move(s, book.a, T.WITHDRAWAL, "2021-03-02", "-30.00")
        add_move(s, book.b, T.CONTRIBUTION, "2021-03-03", "30.00")
    h.services.summary.invalidate()


def test_older_proposals_are_announced(h: Harness, book: Book) -> None:
    _older_pairs(h, book)
    data = get(h, "viewer", "/transfers/candidates").json()
    assert data["total"] == 2  # only the last year
    assert data["older"] == {"start": "2021-03-02", "end": "2025-06-21", "count": 2}
    # the window that the notice links to shows them
    older = get(h, "viewer", "/transfers/candidates?from=2021-03-02&to=2025-06-21").json()
    assert older["total"] == 2 and older["older"] is None
    assert get(h, "viewer", "/transfers/candidates?section=applied").json()["older"] is None
    page = h.call("viewer", "GET", "/transfers/candidates")
    assert page.status_code == 200 and "2021" in page.text


def test_a_window_of_several_years_is_scanned_in_pieces(h: Harness, book: Book) -> None:
    _older_pairs(h, book)
    wide = get(h, "viewer", "/transfers/candidates?from=2020-01-01&to=2026-06-22").json()
    assert wide["total"] == 4 and wide["counts"]["proposals"] == 4
    days = sorted(row["first"]["trade_date"] for row in wide["rows"])
    assert days == ["2021-03-02", "2024-01-10", "2026-06-10", "2026-06-12"]
    assert wide["older"] is None
    # a pair across two pieces (the pieces are 732 days, the newest ends on 2026-06-22)
    with h.services.factory.begin() as s:
        add_move(s, book.a, T.WITHDRAWAL, "2024-06-20", "-12.00")
        add_move(s, book.b, T.CONTRIBUTION, "2024-06-22", "12.00")
    wide = get(h, "viewer", "/transfers/candidates?from=2020-01-01&to=2026-06-22").json()
    assert wide["total"] == 5


def test_a_wrong_window_is_said_on_the_page(h: Harness, book: Book) -> None:
    for query in ("from=2026-06-11&to=2026-06-10", "from=1990-01-01&to=2026-01-02"):
        page = h.call("viewer", "GET", f"/transfers/candidates?{query}")
        assert page.status_code == 200, query
        assert 'id="f-from"' in page.text and "alert-warning" in page.text


# ----------------------------------------------------------- settlement account of an account


def test_settlement_account_can_be_removed_unless_charges_were_ignored(
    h: Harness, book: Book
) -> None:
    def account_row(account_id: int) -> m.Account:
        with h.services.factory() as s:
            row = s.get(m.Account, account_id)
            assert row is not None
            s.expunge(row)
            return row

    assert (
        post(h, "admin", f"/accounts/{book.fund}", {"settlement_account_id": book.a}).status_code
        == 200
    )
    assert account_row(book.fund).settlement_account_id == book.a
    # With A paying for F, the line of A duplicates the buy: `ignore` deletes it.
    r = post(h, "admin", "/transfers/candidates/apply", {"key": ckey(book), "action": "ignore"})
    assert r.status_code == 200, r.text
    match_id = r.json()["id"]
    for value in (None, book.b):
        r = post(h, "admin", f"/accounts/{book.fund}", {"settlement_account_id": value})
        assert r.status_code == 409 and r.json()["error"] == "E_SETTLEMENT_HAS_MATCHES"
        assert r.json()["count"] == 1
    assert account_row(book.fund).settlement_account_id == book.a
    # Other fields still save; leaving the settlement out keeps it.
    assert post(h, "admin", f"/accounts/{book.fund}", {"number_hint": "1234"}).status_code == 200
    assert account_row(book.fund).settlement_account_id == book.a
    assert post(h, "admin", f"/transfers/matches/{match_id}/undo").status_code == 200
    r = post(
        h, "admin", f"/accounts/{book.fund}", {"settlement_account_id": None, "number_hint": None}
    )
    assert r.status_code == 200, r.text
    row = account_row(book.fund)
    assert row.settlement_account_id is None and row.number_hint is None
    bad = post(h, "admin", f"/accounts/{book.fund}", {"settlement_account_id": book.fund})
    assert bad.status_code == 400
    missing = post(h, "admin", f"/accounts/{book.fund}", {"settlement_account_id": 99999})
    assert missing.status_code == 404, missing.text


# ------------------------------------------------------------------- bulk decisions (6.6.4 bis)


def test_apply_many_and_undo_many(h: Harness, book: Book) -> None:
    window = {"from": "2026-06-01", "to": "2026-06-30"}
    for who in ("viewer", "guest", "anon"):
        assert post(
            h, who, "/transfers/candidates/apply-many", {**window, "all_safe": True}
        ).status_code in (401, 403)
    assert (
        post(h, "admin", "/transfers/candidates/apply-many", window).status_code == 400
    )  # nothing chosen
    bad = post(h, "admin", "/transfers/candidates/apply-many", {**window, "keys": ["transfer:x"]})
    assert bad.status_code == 400
    done = post(h, "admin", "/transfers/candidates/apply-many", {**window, "keys": [tkey(book)]})
    assert done.status_code == 200, done.text
    assert done.json()["applied"] == 1 and done.json()["skipped"] == 0
    assert movement(h, book.out).transfer_peer_id == book.inn  # type: ignore[union-attr]
    rest = post(h, "admin", "/transfers/candidates/apply-many", {**window, "all_safe": "true"})
    assert rest.status_code == 200 and rest.json()["applied"] == 1  # the charge, the safe rest
    with h.services.factory() as s:
        ids = list(
            s.scalars(
                select(m.MovementMatch.id).where(m.MovementMatch.status == m.MatchStatus.APPLIED)
            )
        )
    assert len(ids) == 2
    undone = post(h, "admin", "/transfers/matches/undo-many", {"ids": [str(i) for i in ids]})
    assert undone.status_code == 200, undone.text
    assert movement(h, book.out).transfer_peer_id is None  # type: ignore[union-attr]
    assert post(h, "admin", "/transfers/matches/undo-many", {"ids": []}).status_code == 400
    assert post(h, "viewer", "/transfers/matches/undo-many", {"ids": [1]}).status_code == 403


def test_pending_fragment(h: Harness, book: Book) -> None:
    url = "/transfers/candidates/pending?from=2026-06-01&to=2026-06-30"
    r = h.call("viewer", "GET", url, headers={"HX-Request": "true"})
    assert r.status_code == 200, r.text
    assert "2 propuestas seguras" in r.text and "apply-many" not in r.text
    assert "apply-many" in h.call("admin", "GET", url, headers={"HX-Request": "true"}).text
    data = get(h, "viewer", url).json()
    assert (data["safe"], data["doubtful"], data["truncated"]) == (2, 0, False)
    assert get(h, "viewer", "/transfers/candidates/pending").status_code == 400
    assert get(h, "guest", url).status_code in (401, 403)
