"""Reconciliation in the import pipeline: statement balances, anticipated reconciliation (5.7).

Phase 4 criterion 3 (a sign inverted in one row of a statement is caught by the balance check and
stops the import) and the rules of SPEC 5.7 for cash statements and positions files. Invented data.
"""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.db import models as m
from app.imports.reconciliation import Reconciler, ReconciliationError
from app.imports.types import ImportError_, ImportTarget, PreviewDecisions
from app.logging import configure_logging
from tests.imports.recon_support import ASOF, MT, add, extend_seed, snapshot
from tests.imports.service_support import ADMIN, Env, add_profile, count
from tests.imports.test_service_kinds import (
    CASH_PROFILE,
    HOLDINGS,
    POSITIONS_PROFILE,
    STATEMENT,
)

D = Decimal


@pytest.fixture
def ids(env: Env) -> dict[str, int]:
    return extend_seed(env)


# ------------------------------------------------------------------ criterion 3


def test_one_inverted_sign_in_a_statement_stops_the_import(env: Env, ids: dict[str, int]) -> None:
    pid = add_profile(env, CASH_PROFILE)
    target = ImportTarget(account_id=ids["cash"])
    assert env.importer.preview(STATEMENT, pid, target, ADMIN).can_commit  # the intact file
    inverted = STATEMENT.replace(b"300,00;1.300,00", b"-300,00;1.300,00")
    assert inverted != STATEMENT
    pv = env.importer.preview(inverted, pid, target, ADMIN)
    mismatches = [i for i in pv.issues if i.code == "E_BALANCE_MISMATCH"]
    assert len(mismatches) == 1 and mismatches[0].field == "balance"
    assert mismatches[0].ref.row == 4  # the row of the inverted amount (row and column, no content)
    assert not pv.can_commit
    with pytest.raises(ImportError_) as exc:
        env.importer.commit(pv.batch_id, ADMIN)
    assert exc.value.code == "E_BATCH_NOT_READY"
    assert count(env, m.Movement) == 0 and count(env, m.PositionSnapshot) == 0


# ------------------------------------------------------------------ last balance as a snapshot


def test_last_balance_is_stored_as_a_cash_snapshot_and_rolled_back(
    env: Env, ids: dict[str, int]
) -> None:
    pid = add_profile(env, CASH_PROFILE)
    target = ImportTarget(account_id=ids["cash"])
    pv = env.importer.preview(STATEMENT, pid, target, ADMIN)
    assert pv.reconciliation is not None and pv.reconciliation.kind == "cash"
    (check,) = pv.reconciliation.balances
    assert (check.account_id, check.currency, check.as_of) == (
        ids["cash"],
        "EUR",
        date(2024, 3, 10),
    )
    assert check.declared == D("1101.50") and check.computed == D("1101.50") and check.ok
    assert pv.reconciliation.ok

    result = env.importer.commit(pv.batch_id, ADMIN)
    assert result.cash_snapshots == 1 and result.positions == 0
    with env.factory() as s:
        snap = s.scalars(select(m.PositionSnapshot)).one()
        assert (snap.account_id, snap.as_of, snap.complete) == (
            ids["cash"],
            date(2024, 3, 10),
            False,
        )
        assert snap.import_batch_id == pv.batch_id
        line = s.scalars(select(m.DeclaredPosition)).one()
        assert (line.instrument_id, line.units, line.value, line.currency) == (
            None, None, D("1101.50"), "EUR",
        )  # fmt: skip
    status = Reconciler(env.factory).overview()[0]
    assert status.status == "ok" and status.from_cash_statement and status.diff_lines == 0

    again = env.importer.preview(STATEMENT, pid, target, ADMIN)  # same file: all duplicates
    assert again.counts["ok"] == 0 and again.reconciliation is not None and again.reconciliation.ok
    again = env.importer.resolve(again.batch_id, PreviewDecisions(acknowledge_dedupe=True), ADMIN)
    second = env.importer.commit(again.batch_id, ADMIN)
    assert second.cash_snapshots == 1  # stored per batch, even if identical (F4-B5)
    assert count(env, m.PositionSnapshot) == 2

    env.importer.rollback(pv.batch_id, ADMIN)  # the first batch's snapshot goes with it
    assert count(env, m.PositionSnapshot) == 1 and count(env, m.DeclaredPosition) == 1
    assert Reconciler(env.factory).overview()[0].snapshot_id is not None  # the second one remains


def test_statement_that_does_not_reach_the_stored_cash_is_flagged_in_the_preview(
    env: Env, ids: dict[str, int]
) -> None:
    add(env, account=ids["cash"], type=MT.CONTRIBUTION, day=date(2024, 2, 1), amount=D("5"))
    pid = add_profile(env, CASH_PROFILE)
    pv = env.importer.preview(STATEMENT, pid, ImportTarget(account_id=ids["cash"]), ADMIN)
    assert pv.counts["skipped"] == 1  # the opening balance: the account has movements
    assert pv.reconciliation is not None and not pv.reconciliation.ok
    (check,) = pv.reconciliation.balances
    assert check.declared == D("1101.50") and check.computed == D("101.50") and not check.ok
    env.importer.commit(pv.batch_id, ADMIN)  # a mismatch is information: it does not block
    status = Reconciler(env.factory).overview()[0]
    assert status.status == "diff" and status.diff_lines == 1


def test_a_statement_without_balance_has_no_anticipated_reconciliation(
    env: Env, ids: dict[str, int]
) -> None:
    profile = CASH_PROFILE.replace(', balance: "Balance"', "").replace(
        "cash: {opening_balance: from_first_row, balance_check: true}\n", ""
    )
    pid = add_profile(env, profile)
    data = b"Date;Concept;Amount\n01/03/2024;Salary invented;10,00\n"
    pv = env.importer.preview(data, pid, ImportTarget(account_id=ids["cash"]), ADMIN)
    assert pv.can_commit and pv.reconciliation is None
    assert env.importer.commit(pv.batch_id, ADMIN).cash_snapshots == 0


# ------------------------------------------------------------------ positions preview


def test_positions_preview_reconciles_against_the_current_ledger(
    env: Env, ids: dict[str, int]
) -> None:
    pid = add_profile(env, POSITIONS_PROFILE)
    target = ImportTarget(account_id=ids["cash"], as_of=ASOF)
    empty = env.importer.preview(HOLDINGS, pid, target, ADMIN)
    assert empty.reconciliation is not None and empty.reconciliation.kind == "positions"
    (report,) = empty.reconciliation.reports
    assert not report.ok and {x.status for x in report.lines} == {"missing_in_ledger"}
    assert (report.account_id, report.as_of) == (ids["cash"], ASOF)
    env.importer.discard(empty.batch_id, ADMIN)

    add(env, account=ids["cash"], type=MT.CONTRIBUTION, day=date(2024, 1, 2), amount=D("107.50"))
    add(env, account=ids["cash"], instrument=ids["fa"], type=MT.BUY, day=date(2024, 1, 3),
        units=D("10"), amount=D("-55"))  # fmt: skip
    add(env, account=ids["cash"], instrument=ids["fb"], type=MT.BUY, day=date(2024, 1, 3),
        units=D("4"), amount=D("-40"))  # fmt: skip
    pv = env.importer.preview(HOLDINGS, pid, target, ADMIN)
    assert pv.reconciliation is not None and pv.reconciliation.ok
    assert pv.reconciliation.unresolved_lines == 0
    env.importer.commit(pv.batch_id, ADMIN)
    assert Reconciler(env.factory).overview()[0].status == "ok"


def test_positions_preview_counts_lines_it_cannot_compare(env: Env, ids: dict[str, int]) -> None:
    pid = add_profile(env, POSITIONS_PROFILE)
    data = HOLDINGS + b"QZ0000000033;Qz Unknown Fund;1;1;2024-03-01;1.00;EUR\n"
    pv = env.importer.preview(data, pid, ImportTarget(account_id=ids["cash"], as_of=ASOF), ADMIN)
    assert pv.unresolved_instruments and pv.reconciliation is not None
    assert pv.reconciliation.unresolved_lines == 1 and len(pv.reconciliation.reports) == 1


# ------------------------------------------------------------------ sentinel


SENTINEL = "SENTINELRCN"


@pytest.fixture
def restore_logging() -> object:
    root, sql = logging.getLogger(), logging.getLogger("sqlalchemy")
    handlers, level, sql_level = root.handlers[:], root.level, sql.level
    yield None
    root.handlers[:] = handlers
    root.setLevel(level)
    sql.setLevel(sql_level)


def test_reconciler_never_logs_or_audits_values(
    env: Env,
    ids: dict[str, int],
    capsys: pytest.CaptureFixture[str],
    restore_logging: object,
) -> None:
    configure_logging(logging.DEBUG)
    logging.getLogger("sqlalchemy").setLevel(logging.DEBUG)
    with env.factory.begin() as s:
        for row in s.scalars(select(m.Instrument)):
            row.name = f"{SENTINEL} {row.id}"
        for acc in s.scalars(select(m.Account)):
            acc.name = f"{SENTINEL} acc {acc.id}"
    add(env, account=ids["funds2"], instrument=ids["fa"], type=MT.BUY, day=date(2024, 1, 3),
        units=D("11.5"), amount=D("-777.31"))  # fmt: skip
    amounts = ["7123.45", "321.98765", "1500.77", "42.4242"]
    rec = Reconciler(env.factory)
    actor = ADMIN
    adj = snapshot(env, ids["funds2"], [
        {"instrument": ids["fa"], "units": D("321.98765"), "cost": D("7123.45")},
        {"instrument": ids["fb"], "units": D("42.4242"), "value": D("1500.77")},
    ])  # fmt: skip
    rec.report(adj)
    rec.adjust(adj, actor)
    rec.review(adj, actor)
    opening = snapshot(env, ids["funds"], [{"instrument": ids["fb"], "units": D("42.4242"),
                                            "cost": D("1500.77")}])  # fmt: skip
    rec.use_as_opening(opening, actor)
    rec.overview()
    with pytest.raises(ReconciliationError):  # a refusal carries a code, never values
        rec.use_as_opening(opening, actor)
    out = capsys.readouterr()
    captured = out.out + out.err
    assert captured  # logging was active
    for token in [SENTINEL, *amounts, "777.31"]:
        assert token not in captured, "value leaked to the logs"
    with env.factory() as s:
        details = " ".join(d or "" for d in s.scalars(select(m.AuditLog.detail)))
        actions = set(s.scalars(select(m.AuditLog.action)))
        assert (s.scalar(select(func.count()).select_from(m.AuditLog)) or 0) > 0
    assert {"reconciliation.adjust", "reconciliation.review", "reconciliation.opening"} <= actions
    for token in [SENTINEL, *amounts, "777.31", "posici", "ajuste"]:
        assert token not in details, "value leaked to audit_log"


def test_saved_tolerances_drive_both_the_preview_and_the_stored_status(
    env: Env, ids: dict[str, int]
) -> None:
    add(env, account=ids["cash"], type=MT.CONTRIBUTION, day=date(2024, 2, 1), amount=D("5"))
    pid = add_profile(env, CASH_PROFILE)
    target = ImportTarget(account_id=ids["cash"])
    pv = env.importer.preview(STATEMENT, pid, target, ADMIN)
    assert pv.reconciliation is not None and not pv.reconciliation.ok  # default: differs by 1000
    env.importer.commit(pv.batch_id, ADMIN)
    assert Reconciler(env.factory).overview()[0].status == "diff"

    with env.factory.begin() as s:  # the stored status is computed on read: no recompute needed
        s.add(m.Setting(key="tolerance_cash", value='"1000"'))
    again = env.importer.preview(STATEMENT, pid, target, ADMIN)  # anticipated path
    assert again.reconciliation is not None and again.reconciliation.ok
    status = Reconciler(env.factory).overview()[0]  # stored-snapshot path
    assert status.status == "ok" and status.diff_lines == 0

    with env.factory.begin() as s:  # an invalid value falls back to the default
        s.get(m.Setting, "tolerance_cash").value = '"abc"'  # type: ignore[union-attr]
    assert Reconciler(env.factory).overview()[0].status == "diff"
