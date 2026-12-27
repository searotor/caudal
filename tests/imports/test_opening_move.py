"""Moving the opening balance when an older statement is imported after a recent one.

Invented data. March is imported first (it creates the opening), then a February statement that
starts earlier: with the admin's acceptance the opening moves to the start of the older file.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.types import MovementType
from app.db import models as m
from app.imports.reconciliation import Reconciler
from app.imports.types import ImportError_, ImportTarget, PreviewDecisions
from tests.imports.service_support import ADMIN, Env, add_profile, count, seed
from tests.imports.test_service_kinds import CASH_PROFILE, STATEMENT

D = Decimal

# Consistent with STATEMENT (whose opening is 1005 on 29/02): the account stood at 1005 on 20/02.
OLD = (
    b"Date;Concept;Amount;Balance\n"
    b"20/02/2024;Interest February;1,00;1.005,00\n"
    b"15/02/2024;Coffee;-9,00;1.004,00\n"
)
MOVE = PreviewDecisions(move_opening=True)


def _openings(env: Env) -> list[m.Movement]:
    with env.factory() as s:
        rows = s.scalars(
            select(m.Movement)
            .where(m.Movement.description == "saldo inicial")
            .order_by(m.Movement.trade_date)
        )
        return list(rows)


def _march(env: Env) -> tuple[int, ImportTarget, int]:
    ids = seed(env)
    pid = add_profile(env, CASH_PROFILE)
    target = ImportTarget(account_id=ids["cash"])
    env.importer.commit(env.importer.preview(STATEMENT, pid, target, ADMIN).batch_id, ADMIN)
    return pid, target, ids["cash"]


def test_march_then_january_moves_the_opening_and_reconciles(env: Env) -> None:
    pid, target, _ = _march(env)
    (old,) = _openings(env)
    assert (old.trade_date, old.amount) == (date(2024, 2, 29), D("1005"))
    pv = env.importer.preview(OLD, pid, target, ADMIN)
    assert pv.openings_movable == 1 and pv.openings_moved == 0 and pv.can_commit
    codes = {i.code for i in pv.issues}
    assert {"W_OPENING_MOVABLE", "W_OPENING_SKIPPED"} <= codes
    assert pv.reconciliation is not None and not pv.reconciliation.ok  # without the opening

    pv = env.importer.resolve(pv.batch_id, MOVE, ADMIN)
    assert pv.openings_moved == 1 and pv.counts["ok"] == 3 and pv.counts["skipped"] == 0
    codes = {i.code for i in pv.issues}
    assert "W_OPENING_MOVABLE" not in codes and "W_OPENING_SKIPPED" not in codes
    assert pv.reconciliation is not None and pv.reconciliation.ok  # the old opening is not counted
    assert len(_openings(env)) == 1  # nothing written before the confirmation

    result = env.importer.commit(pv.batch_id, ADMIN)
    assert result.earliest_date == date(2024, 2, 14)
    (new,) = _openings(env)
    assert (new.trade_date, new.amount) == (date(2024, 2, 14), D("1013"))
    assert new.import_batch_id == pv.batch_id
    assert Reconciler(env.factory).overview()[0].status == "ok"
    with env.factory() as s:
        total = sum(r.amount for r in s.scalars(select(m.Movement)))
    assert total == D("1101.50")  # the March balance still holds: counted once


def test_not_accepted_behaves_as_before(env: Env) -> None:
    pid, target, _ = _march(env)
    pv = env.importer.preview(OLD, pid, target, ADMIN)
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(move_opening=False), ADMIN)
    assert pv.counts["skipped"] == 1 and pv.openings_moved == 0
    assert any(i.code == "W_OPENING_SKIPPED" for i in pv.issues)
    env.importer.commit(pv.batch_id, ADMIN)
    (old,) = _openings(env)
    assert old.trade_date == date(2024, 2, 29)


def test_the_decision_can_be_withdrawn(env: Env) -> None:
    pid, target, _ = _march(env)
    pv = env.importer.preview(OLD, pid, target, ADMIN)
    pv = env.importer.resolve(pv.batch_id, MOVE, ADMIN)
    assert pv.openings_moved == 1
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(move_opening=False), ADMIN)
    assert pv.openings_moved == 0 and pv.openings_movable == 1
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(), ADMIN)  # None: unchanged
    assert pv.openings_moved == 0


def test_rollback_restores_the_previous_opening_exactly(env: Env) -> None:
    pid, target, _ = _march(env)
    (before,) = _openings(env)
    saved = (before.id, before.trade_date, before.amount, before.seq, before.dedupe_key)
    batch = before.import_batch_id
    with env.factory.begin() as s:
        row = s.get_one(m.Movement, before.id)
        row.note, row.extraordinary = "Nota inventada", "no"
    pv = env.importer.resolve(env.importer.preview(OLD, pid, target, ADMIN).batch_id, MOVE, ADMIN)
    env.importer.commit(pv.batch_id, ADMIN)
    env.importer.rollback(pv.batch_id, ADMIN)
    (after,) = _openings(env)
    assert (after.id, after.trade_date, after.amount, after.seq, after.dedupe_key) == saved
    assert (after.note, after.extraordinary) == ("Nota inventada", "no")
    assert after.import_batch_id == batch and after.origin is m.MovementOrigin.PROFILE
    assert count(env, m.Movement) == 5
    # and the older statement can be imported again and moved again
    pv2 = env.importer.resolve(env.importer.preview(OLD, pid, target, ADMIN).batch_id, MOVE, ADMIN)
    env.importer.commit(pv2.batch_id, ADMIN)
    assert [o.trade_date for o in _openings(env)] == [date(2024, 2, 14)]


def test_the_batch_whose_opening_was_moved_cannot_be_reverted_first(env: Env) -> None:
    pid, target, _ = _march(env)
    (old,) = _openings(env)
    assert old.import_batch_id is not None
    pv = env.importer.resolve(env.importer.preview(OLD, pid, target, ADMIN).batch_id, MOVE, ADMIN)
    env.importer.commit(pv.batch_id, ADMIN)
    with pytest.raises(ImportError_) as exc:
        env.importer.rollback(old.import_batch_id, ADMIN)  # March first: refused
    assert exc.value.code == "E_BATCH_CONFLICT"
    env.importer.rollback(pv.batch_id, ADMIN)
    env.importer.rollback(old.import_batch_id, ADMIN)
    assert _openings(env) == [] and count(env, m.Movement) == 0


def test_audit_carries_counts_only(env: Env) -> None:
    pid, target, _ = _march(env)
    pv = env.importer.resolve(env.importer.preview(OLD, pid, target, ADMIN).batch_id, MOVE, ADMIN)
    env.importer.commit(pv.batch_id, ADMIN)
    with env.factory() as s:
        details = [
            r.detail
            for r in s.scalars(select(m.AuditLog))
            if r.detail and "openings_moved" in r.detail
        ]
    assert details and '"openings_moved":1' in details[-1].replace(" ", "")
    assert "1005" not in details[-1] and "1013" not in details[-1]


def test_movements_before_the_new_statement_prevent_the_move(env: Env) -> None:
    pid, target, cash = _march(env)
    with env.factory.begin() as s:
        s.add(
            m.Movement(
                account_id=cash, type=MovementType.CONTRIBUTION, trade_date=date(2024, 2, 1),
                seq=0, amount=D("5"), currency="EUR", origin=m.MovementOrigin.MANUAL,
            )
        )  # fmt: skip
    pv = env.importer.preview(OLD, pid, target, ADMIN)
    assert pv.openings_movable == 0
    assert any(i.code == "W_OPENING_SKIPPED" for i in pv.issues)
    assert not any(i.code == "W_OPENING_MOVABLE" for i in pv.issues)


def test_a_newer_opening_is_not_moved_to_a_later_statement(env: Env) -> None:
    pid, target, _ = _march(env)
    later = b"Date;Concept;Amount;Balance\n20/04/2024;Coffee;-2,00;5,00\n"
    pv = env.importer.preview(later, pid, target, ADMIN)
    assert pv.openings_movable == 0 and pv.counts["skipped"] == 1


def _swap_opening(env: Env, **changes: object) -> None:
    with env.factory.begin() as s:
        row = s.scalars(select(m.Movement).where(m.Movement.description == "saldo inicial")).one()
        for key, value in changes.items():
            setattr(row, key, value)


def test_an_edited_opening_is_not_recognised(env: Env) -> None:
    pid, target, _ = _march(env)
    _swap_opening(env, amount=D("1006"))  # the key no longer matches its date and amount
    pv = env.importer.preview(OLD, pid, target, ADMIN)
    assert pv.openings_movable == 0


def test_an_opening_with_a_transfer_link_is_refused(env: Env) -> None:
    pid, target, cash = _march(env)
    with env.factory.begin() as s:
        peer = m.Movement(
            account_id=cash, type=MovementType.TRANSFER_IN, trade_date=date(2024, 3, 20),
            seq=0, amount=D("1"), currency="EUR", origin=m.MovementOrigin.MANUAL,
        )  # fmt: skip
        s.add(peer)
        s.flush()
        opening = s.scalars(
            select(m.Movement).where(m.Movement.description == "saldo inicial")
        ).one()
        peer.transfer_peer_id = opening.id
    pv = env.importer.preview(OLD, pid, target, ADMIN)
    assert pv.openings_movable == 0  # not offered
    pv = env.importer.resolve(pv.batch_id, MOVE, ADMIN)  # forced decision: refused
    assert any(i.code == "E_OPENING_NOT_MOVABLE" for i in pv.issues)
    assert pv.openings_moved == 0 and not pv.can_commit
    with pytest.raises(ImportError_) as exc:
        env.importer.commit(pv.batch_id, ADMIN)
    assert (exc.value.code, exc.value.detail) == ("E_BATCH_NOT_READY", "opening")
    assert len(_openings(env)) == 1


def test_an_opening_written_by_a_reconciliation_is_refused(env: Env) -> None:
    pid, target, cash = _march(env)
    with env.factory.begin() as s:
        snap = m.PositionSnapshot(
            account_id=cash, as_of=date(2024, 2, 29), complete=False,
        )  # fmt: skip
        s.add(snap)
        s.flush()
        row = s.scalars(select(m.Movement).where(m.Movement.description == "saldo inicial")).one()
        row.origin = m.MovementOrigin.RECONCILIATION
        row.reconciliation_kind = "opening"
        row.reconciliation_snapshot_id = snap.id
    pv = env.importer.preview(OLD, pid, target, ADMIN)
    assert pv.openings_movable == 0 and pv.counts["skipped"] == 1
    pv = env.importer.resolve(pv.batch_id, MOVE, ADMIN)
    assert any(i.code == "E_OPENING_NOT_MOVABLE" for i in pv.issues) and not pv.can_commit


def test_a_stale_acceptance_is_rechecked_at_the_commit(env: Env) -> None:
    pid, target, cash = _march(env)
    pv = env.importer.resolve(env.importer.preview(OLD, pid, target, ADMIN).batch_id, MOVE, ADMIN)
    with env.factory.begin() as s:
        s.add(
            m.Movement(
                account_id=cash, type=MovementType.CONTRIBUTION, trade_date=date(2024, 1, 5),
                seq=0, amount=D("5"), currency="EUR", origin=m.MovementOrigin.MANUAL,
            )
        )  # fmt: skip
    assert env.importer.get_preview(pv.batch_id, ADMIN).openings_moved == 0  # recomputed
    env.importer.commit(pv.batch_id, ADMIN)
    assert [o.trade_date for o in _openings(env)] == [date(2024, 2, 29)]


def test_the_api_body_carries_the_decision() -> None:
    from app.api.routes.imports_routes import DecisionsBody

    assert DecisionsBody().build().move_opening is None
    assert DecisionsBody(move_opening=True).build().move_opening is True
    assert DecisionsBody(move_opening=False).build().move_opening is False


def test_chained_moves_must_be_reverted_newest_first(env: Env) -> None:
    pid, target, _ = _march(env)  # A: opening on 29/02
    (opening_a,) = _openings(env)
    b = env.importer.resolve(env.importer.preview(OLD, pid, target, ADMIN).batch_id, MOVE, ADMIN)
    env.importer.commit(b.batch_id, ADMIN)  # B moves A's opening to 14/02
    older = (
        b"Date;Concept;Amount;Balance\n"
        b"10/02/2024;Interest;1,00;1.013,00\n"
        b"05/02/2024;Coffee;-3,00;1.012,00\n"
    )
    c = env.importer.resolve(env.importer.preview(older, pid, target, ADMIN).batch_id, MOVE, ADMIN)
    env.importer.commit(c.batch_id, ADMIN)  # C moves B's opening to 04/02
    assert [o.trade_date for o in _openings(env)] == [date(2024, 2, 4)]
    with pytest.raises(ImportError_) as exc:
        env.importer.rollback(b.batch_id, ADMIN)
    assert exc.value.code == "E_BATCH_CONFLICT"
    env.importer.rollback(c.batch_id, ADMIN)  # newest first: B's opening comes back
    assert [o.trade_date for o in _openings(env)] == [date(2024, 2, 14)]
    env.importer.rollback(b.batch_id, ADMIN)
    (back,) = _openings(env)
    assert back.id == opening_a.id and back.trade_date == date(2024, 2, 29)


def test_rollback_clears_the_saved_openings(env: Env) -> None:
    pid, target, _ = _march(env)
    pv = env.importer.resolve(env.importer.preview(OLD, pid, target, ADMIN).batch_id, MOVE, ADMIN)
    env.importer.commit(pv.batch_id, ADMIN)
    env.importer.rollback(pv.batch_id, ADMIN)
    with env.factory() as s:
        assert s.get(m.ImportBatch, pv.batch_id).state == "{}"  # type: ignore[union-attr]


# A full statement that starts with the account at zero: it makes no opening of its own, but the
# opening of March already counts its movements (0.1.0.dev10).
FROM_ZERO = (
    b"Date;Concept;Amount;Balance\n"
    b"20/02/2024;Interest February;1,00;1.005,00\n"
    b"15/02/2024;Coffee;-9,00;1.004,00\n"
    b"10/02/2024;Transfer from savings;1.013,00;1.013,00\n"
)


def test_a_statement_from_zero_offers_removing_the_old_opening(env: Env) -> None:
    pid, target, _ = _march(env)
    (before,) = _openings(env)
    saved = (before.id, before.trade_date, before.amount, before.dedupe_key)
    pv = env.importer.preview(FROM_ZERO, pid, target, ADMIN)
    assert pv.openings_movable == 1 and pv.openings_moved == 0
    assert "W_OPENING_MOVABLE" in {i.code for i in pv.issues}
    pv = env.importer.resolve(pv.batch_id, MOVE, ADMIN)
    assert pv.openings_moved == 1 and pv.counts["ok"] == 3
    assert pv.reconciliation is not None and pv.reconciliation.ok
    env.importer.commit(pv.batch_id, ADMIN)
    assert _openings(env) == []  # removed, and none in its place: the account started at zero
    with env.factory() as s:
        total = sum(r.amount for r in s.scalars(select(m.Movement)))
    assert total == D("1101.50")  # the March balance, counted once
    env.importer.rollback(pv.batch_id, ADMIN)
    (after,) = _openings(env)
    assert (after.id, after.trade_date, after.amount, after.dedupe_key) == saved


# The same statement from zero but ending earlier: what happened between 16/02 and the March
# opening is in no file, so the old opening is kept (0.1.0.dev10).
FROM_ZERO_SHORT = (
    b"Date;Concept;Amount;Balance\n"
    b"15/02/2024;Coffee;-9,00;1.004,00\n"
    b"10/02/2024;Transfer from savings;1.013,00;1.013,00\n"
)
OLD_SHORT = b"Date;Concept;Amount;Balance\n15/02/2024;Coffee;-9,00;1.004,00\n"


@pytest.mark.parametrize("content", [FROM_ZERO_SHORT, OLD_SHORT])
def test_a_statement_that_ends_before_the_old_opening_keeps_it(env: Env, content: bytes) -> None:
    pid, target, _ = _march(env)
    pv = env.importer.preview(content, pid, target, ADMIN)
    assert pv.openings_movable == 0
    assert "W_OPENING_GAP" in {i.code for i in pv.issues}
    pv = env.importer.resolve(pv.batch_id, MOVE, ADMIN)
    assert pv.openings_moved == 0
    env.importer.commit(pv.batch_id, ADMIN)
    assert len(_openings(env)) == 1
