"""``MatchService``: the screen "Posibles traspasos" (SPEC 6.6.4), apply, undo, dismiss, restore
and the limits (phase 7 criteria 5 to 8)."""

from __future__ import annotations

import time
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import func, insert, select

from app.cashflow.counted import load_counted
from app.core.types import Actor, Role
from app.db import models as m
from app.imports import matches
from app.imports.manual import ManualMovements
from app.imports.matches import MatchError, MatchService
from app.imports.matching import MatchKey
from app.imports.types import ImportTarget
from tests.imports.cashflow_support import add_movements
from tests.imports.match_support import (
    build_book,
    install_profile,
    match_rows,
    statement_csv,
    stored_rows,
)
from tests.imports.service_support import ADMIN, VIEWER, Env

D = Decimal
GUEST = Actor(kind="user", id="3", role=Role.GUEST)
MARCH = (date(2025, 3, 1), date(2025, 3, 31))


@pytest.fixture
def world(env: Env) -> dict[str, int]:
    """The book of 6.6.7 and the statement of C imported without accepting anything: ids of the
    statement rows by name (``r1`` ...) are those of stored movements."""
    ids = build_book(env)
    profile = install_profile(env)
    pv = env.importer.preview(statement_csv(), profile, ImportTarget(account_id=ids["C"]), ADMIN)
    env.importer.commit(pv.batch_id, ADMIN)
    with env.factory() as s:
        for name in ("r1", "r2", "r3", "r4", "r5", "r6", "r7", "r8", "r9"):
            ids[name] = s.scalars(
                select(m.Movement.id).where(m.Movement.external_id == name.upper())
            ).one()
    ids["batch"] = pv.batch_id
    return ids


@pytest.fixture
def svc(env: Env) -> MatchService:
    return MatchService(env.factory, today=lambda: date(2025, 3, 31))


def page(svc: MatchService, section: str = "proposals", **kw: object):  # type: ignore[no-untyped-def]
    return svc.page(ADMIN, start=MARCH[0], end=MARCH[1], section=section, **kw)  # type: ignore[arg-type]


def keys(found: matches.MatchPage) -> set[MatchKey]:
    return {r.key for r in found.rows}


def transfer(ids: dict[str, int], a: str, b: str) -> MatchKey:
    return MatchKey("transfer", ids[a], ids[b])


# --------------------------------------------------------------------------- reading


def test_the_screen_lists_the_same_three_proposals_and_two_ambiguous(
    svc: MatchService, world: dict[str, int]
) -> None:
    proposals = page(svc)
    assert keys(proposals) == {
        transfer(world, "r1", "m1"),
        MatchKey("charge", 8, world["r7"]),
        MatchKey("charge", 9, world["r8"]),
    }
    assert (proposals.total, proposals.page, proposals.pages, proposals.truncated) == (
        3,
        1,
        1,
        False,
    )
    by_key = {r.key: r for r in proposals.rows}
    assert by_key[MatchKey("charge", 8, world["r7"])].action == "link"
    assert by_key[MatchKey("charge", 9, world["r8"])].action == "ignore"
    first = by_key[transfer(world, "r1", "m1")]
    assert first.first.amount == D("-1000.00") and first.second.movement_id == 1 and first.days == 1
    ambiguous = page(svc, "ambiguous")
    assert ambiguous.total == 2 and len(ambiguous.rows) == 4  # one row per candidate
    legs = {r.key.second if r.key.kind == "charge" else r.key.first for r in ambiguous.rows}
    assert legs == {world["r2"], world["r9"]}
    assert keys(page(svc, kind="charge")) == {
        MatchKey("charge", 8, world["r7"]), MatchKey("charge", 9, world["r8"]),
    }  # fmt: skip
    assert page(svc, "applied").rows == [] and page(svc, "dismissed").rows == []


def test_the_window_decides_which_pairs_are_listed(
    svc: MatchService, world: dict[str, int]
) -> None:
    early = svc.page(ADMIN, start=date(2025, 3, 1), end=date(2025, 3, 4), section="proposals")
    assert keys(early) == {transfer(world, "r1", "m1")}  # the date of the first side is March 3
    assert svc.page(ADMIN, start=None, end=None, section="proposals").total >= 0  # defaults


def test_levels_and_parameters(svc: MatchService, world: dict[str, int]) -> None:
    assert svc.page(VIEWER, start=MARCH[0], end=MARCH[1]).total == 3  # a viewer reads
    with pytest.raises(PermissionError):
        svc.page(GUEST, start=MARCH[0], end=MARCH[1])
    key = transfer(world, "r1", "m1")
    for act in (
        lambda: svc.apply(key, VIEWER),
        lambda: svc.dismiss(key, VIEWER),
        lambda: svc.undo(1, VIEWER),
        lambda: svc.restore(1, VIEWER),
    ):
        with pytest.raises(PermissionError):
            act()
    for start, end in ((date(2025, 3, 5), date(2025, 3, 4)), (date(1990, 1, 1), date(2025, 3, 1))):
        with pytest.raises(MatchError) as err:
            svc.page(ADMIN, start=start, end=end)
        assert err.value.code == "E_SCAN_RANGE"
    svc.page(ADMIN, start=date(2023, 3, 1), end=date(2025, 3, 1))  # 731 days exactly
    for bad in ({"section": "x"}, {"kind": "x"}, {"page": 0}):
        with pytest.raises(Exception) as bad_err:
            svc.page(ADMIN, start=MARCH[0], end=MARCH[1], **bad)  # type: ignore[arg-type]
        assert getattr(bad_err.value, "code", None) == "E_RANGE"


def test_more_than_the_scan_limit_computes_nothing(
    svc: MatchService, world: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(matches, "SCAN_MAX", 5)
    found = page(svc)
    assert found.truncated and found.rows == [] and found.total == 0
    assert page(svc, "applied").truncated is False  # these sections come from SQL


def test_the_screen_answers_fast_with_ten_thousand_movements(
    env: Env, svc: MatchService, world: dict[str, int]
) -> None:
    rows = []
    for n in range(10_000):
        out = n % 2 == 0
        rows.append({
            "account_id": world["A"] if out else world["C"], "seq": 0, "currency": "EUR",
            "type": m.MovementType.WITHDRAWAL if out else m.MovementType.CONTRIBUTION,
            "trade_date": date(2025, 3, 1) + timedelta(days=n % 28),
            "amount": D(-(n // 7 + 1)) if out else D(n // 7 + 1),
            "origin": m.MovementOrigin.MANUAL,
        })  # fmt: skip
    with env.factory.begin() as s:
        s.execute(insert(m.Movement), rows)
    started = time.perf_counter()
    found = page(svc)
    assert time.perf_counter() - started < 2.0
    assert not found.truncated and found.total > 0


# --------------------------------------------------------------------------- apply and undo


def snapshot(env: Env) -> list[dict[str, object]]:
    return stored_rows(env)


def test_apply_and_undo_a_transfer_leave_the_book_as_it_was(
    env: Env, svc: MatchService, world: dict[str, int]
) -> None:
    before = snapshot(env)
    key = transfer(world, "r1", "m1")
    match_id = svc.apply(key, ADMIN)
    out, inn = (s for s in snapshot(env) if s["id"] in (world["r1"], 1))
    assert {out["type"].value, inn["type"].value} == {"transfer_out", "transfer_in"}  # type: ignore[attr-defined]
    assert out["transfer_peer_id"] == inn["id"] and inn["transfer_peer_id"] == out["id"]
    assert page(svc, "applied").rows[0].match_id == match_id
    assert page(svc, "applied").rows[0].origin == "screen"
    assert key not in keys(page(svc))
    dismissed_id = svc.undo(match_id, ADMIN)
    assert snapshot(env) == before
    assert [r.id for r in match_rows(env)] == [dismissed_id]
    assert keys(page(svc, "dismissed")) == {key}
    assert key not in keys(page(svc))  # undo leaves the pair dismissed
    svc.restore(dismissed_id, ADMIN)
    assert key in keys(page(svc)) and match_rows(env) == []


def test_apply_and_undo_a_charge_ignore_reinserts_the_line_with_the_same_id(
    env: Env, svc: MatchService, world: dict[str, int]
) -> None:
    with env.factory.begin() as s:
        line = s.get_one(m.Movement, world["r8"])
        line.note, line.extraordinary = "Nota inventada", "yes"
    before = snapshot(env)
    key = MatchKey("charge", 9, world["r8"])
    match_id = svc.apply(key, ADMIN, expected_action="ignore")
    assert all(s["id"] != world["r8"] for s in snapshot(env))  # the line is gone
    (row,) = match_rows(env)
    assert (row.kind, row.status, row.action, row.second_id) == (
        m.MatchKind.CHARGE, m.MatchStatus.APPLIED, m.MatchAction.IGNORE, None,
    )  # fmt: skip
    assert row.absorbed_dedupe_key is not None and row.absorbed_account_id == world["C"]
    assert row.absorbed_batch_id == world["batch"] and row.import_batch_id is None
    assert page(svc, "applied").rows[0].second.amount == D("-500.00")  # described from `original`
    svc.undo(match_id, ADMIN)
    assert snapshot(env) == before  # same id, every column
    assert keys(page(svc, "dismissed")) == {key}


def test_apply_and_undo_a_charge_link_restores_the_cash_account(
    env: Env, svc: MatchService, world: dict[str, int]
) -> None:
    before = snapshot(env)
    key = MatchKey("charge", 8, world["r7"])
    match_id = svc.apply(key, ADMIN, expected_action="link")
    op = next(s for s in snapshot(env) if s["id"] == 8)
    assert op["cash_account_id"] == world["C"]
    svc.undo(match_id, ADMIN)
    assert snapshot(env) == before


def test_the_tombstone_of_a_screen_charge_makes_a_reimport_duplicate(
    env: Env, svc: MatchService, world: dict[str, int]
) -> None:
    svc.apply(MatchKey("charge", 9, world["r8"]), ADMIN)
    again = env.importer.preview(
        statement_csv(),
        install_profile(env, "\n".join(_profile_lines())),
        ImportTarget(account_id=world["C"]),
        ADMIN,
    )  # same profile under another name: same dedupe keys
    assert again.counts["duplicate"] == 9  # r8 by tombstone, the others by their rows


def _profile_lines() -> list[str]:
    from tests.imports.match_support import PROFILE

    return PROFILE.replace("statement by sign", "statement by sign copy").splitlines()


def test_errors(env: Env, svc: MatchService, world: dict[str, int]) -> None:
    key = transfer(world, "r1", "m1")
    wrong_action = MatchKey("charge", 8, world["r7"])
    with pytest.raises(MatchError) as stale:
        svc.apply(wrong_action, ADMIN, expected_action="ignore")  # the server computes link
    assert stale.value.code == "E_MATCH_STALE"
    for bad in (
        transfer(world, "r3", "m4"),  # the entry before the exit
        MatchKey("charge", 8, world["r8"]),  # other amount
        MatchKey("transfer", 777, 778),  # no such movements
    ):
        with pytest.raises(MatchError) as err:
            svc.apply(bad, ADMIN)
        assert err.value.code == "E_MATCH_NOT_ELIGIBLE"
        with pytest.raises(MatchError) as err2:
            svc.dismiss(bad, ADMIN)
        assert err2.value.code == "E_MATCH_NOT_ELIGIBLE"
    match_id = svc.apply(key, ADMIN)
    with pytest.raises(MatchError) as again:  # already applied: no longer eligible
        svc.apply(key, ADMIN)
    assert again.value.code == "E_MATCH_NOT_ELIGIBLE"
    for call in (lambda: svc.undo(9999, ADMIN), lambda: svc.restore(match_id, ADMIN)):
        with pytest.raises(MatchError) as nf:
            call()
        assert nf.value.code == "E_MATCH_NOT_FOUND"
    assert svc.dismiss(transfer(world, "r2", "m3"), ADMIN) == svc.dismiss(
        transfer(world, "r2", "m3"), ADMIN
    )  # idempotent
    with pytest.raises(Exception) as shape:
        svc.apply(MatchKey("transfer", matches.SourceRef(1, 2, None), 1), ADMIN)
    assert getattr(shape.value, "code", None) == "E_RANGE"


def test_undoing_a_charge_whose_key_was_taken_meanwhile_is_stale(
    env: Env, svc: MatchService, world: dict[str, int]
) -> None:
    match_id = svc.apply(MatchKey("charge", 9, world["r8"]), ADMIN)
    (row,) = match_rows(env)
    with env.factory.begin() as s:  # someone adds a movement with the same key
        s.add(
            m.Movement(
                account_id=world["C"], type=m.MovementType.WITHDRAWAL,
                trade_date=date(2025, 3, 12), amount=D("-1"), currency="EUR",
                origin=m.MovementOrigin.MANUAL, dedupe_key=row.absorbed_dedupe_key,
            )
        )  # fmt: skip
    before = snapshot(env)
    with pytest.raises(MatchError) as err:
        svc.undo(match_id, ADMIN)
    assert err.value.code == "E_MATCH_STALE"
    assert snapshot(env) == before and len(match_rows(env)) == 1  # nothing changed


def test_dismissing_a_pair_removes_the_proposal_and_survives_a_reload(
    env: Env, svc: MatchService, world: dict[str, int]
) -> None:
    key = transfer(world, "r1", "m1")
    match_id = svc.dismiss(key, ADMIN)
    assert key not in keys(page(svc))
    assert key not in keys(MatchService(env.factory).page(ADMIN, start=MARCH[0], end=MARCH[1]))
    # r2 / m3 dismissed: (r2, m2) becomes a proposal
    svc.dismiss(transfer(world, "r2", "m3"), ADMIN)
    assert transfer(world, "r2", "m2") in keys(page(svc))
    svc.restore(match_id, ADMIN)
    assert key in keys(page(svc))


def test_audit_rows_carry_ids_only(env: Env, svc: MatchService, world: dict[str, int]) -> None:
    match_id = svc.apply(transfer(world, "r1", "m1"), ADMIN)
    dismissed = svc.undo(match_id, ADMIN)
    svc.restore(dismissed, ADMIN)
    svc.dismiss(transfer(world, "r2", "m3"), ADMIN)
    with env.factory() as s:
        rows = list(
            s.scalars(
                select(m.AuditLog).where(m.AuditLog.action.like("match.%")).order_by(m.AuditLog.id)
            )
        )
    assert [r.action for r in rows] == [
        "match.apply",
        "match.undo",
        "match.restore",
        "match.dismiss",
    ]
    assert all(r.object_type == "movement_match" for r in rows)
    first = rows[0].detail or ""
    assert (
        '"kind":"transfer"' in first and '"origin":"screen"' in first and '"batch_id":null' in first
    )
    for text in (r.detail or "" for r in rows):
        assert "1000" not in text and "Stored memo" not in text


def test_the_statement_import_did_not_leave_matches(env: Env, world: dict[str, int]) -> None:
    del world
    with env.factory() as s:
        assert s.scalar(select(func.count()).select_from(m.MovementMatch)) == 0
    assert ManualMovements is not None


def test_earlier_accepted_transfers_and_absorbed_lines_do_not_count(
    env: Env, svc: MatchService, world: dict[str, int]
) -> None:
    """SPEC 13 row 8a: rows and first month are the same as without them."""

    def counted() -> tuple[object, object]:
        with env.factory() as session:
            found = load_counted(session, b"k" * 32)
        return found.rows, found.first_month

    before = counted()
    base = {"description": "Old", "counterparty": "Invented payee"}
    add_movements(
        env,
        [
            {"id": 101, "account": world["C"], "type": "withdrawal", "day": "2024-06-03",
             "amount": "-77.00", **base},
            {"id": 102, "account": world["A"], "type": "contribution", "day": "2024-06-04",
             "amount": "77.00", **base},
            {"id": 103, "account": world["S"], "type": "buy", "day": "2024-07-01",
             "amount": "-55.00", "instrument_id": world["fund"], "units": D(1), "price": D(55),
             **base},
            {"id": 104, "account": world["C"], "type": "withdrawal", "day": "2024-07-02",
             "amount": "-55.00", **base},
        ],
    )  # fmt: skip
    assert counted() != before
    svc.apply(MatchKey("transfer", 101, 102), ADMIN)
    svc.apply(MatchKey("charge", 103, 104), ADMIN)
    with env.factory() as session:
        assert session.get(m.Movement, 104) is None  # the line was absorbed
    assert counted() == before


def test_reverting_the_import_batch_deletes_the_planned_link(
    env: Env, world: dict[str, int]
) -> None:
    with env.factory.begin() as s:
        item = m.PlannedItem(
            direction=m.PlannedDirection.EXPENSE,
            name="Invented",
            amount=D("99.99"),
            currency="EUR",
            first_due=date(2025, 3, 25),
            recurrence=m.Recurrence.NONE,
            tracked_from=date(2025, 3, 1),
            active=True,
        )
        s.add(item)
        s.flush()
        s.add(
            m.PlannedLink(
                item_id=item.id,
                due_on=date(2025, 3, 25),
                movement_id=world["r4"],
                status=m.PlannedLinkStatus.APPLIED,
                created_by="u",
            )
        )
    env.importer.rollback(world["batch"], ADMIN)
    with env.factory() as s:
        assert list(s.scalars(select(m.PlannedLink))) == []
