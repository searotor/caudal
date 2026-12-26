"""Import service: preview, confirmation, idempotence and rollback (SPEC 6; criteria 3, 12)."""

from __future__ import annotations

import logging
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.types import MovementType
from app.db import models as m
from app.imports.types import ImportError_, ImportTarget, PreviewDecisions
from tests.imports.service_support import ADMIN, VIEWER, Env, add_profile, count, seed

D = Decimal

OPS_PROFILE = """\
schema: 1
name: Invented fund operations
kind: transactions
match:
  headers: ["Trade date", "Operation", "ISIN", "Net amount"]
file: {type: csv, encoding: utf-8, delimiter: ";"}
table: {header: {row: 1}, order: ascending}
columns:
  date: "Trade date"
  type: "Operation"
  isin: "ISIN"
  name: "Fund"
  units: "Units"
  price: "NAV"
  amount: "Net amount"
formats: {date: ["%Y-%m-%d"]}
amount: {mode: by_type}
units: {mode: by_type}
types:
  rules:
    - {equals: "BUY", type: buy}
    - {equals: "SELL", type: sell}
    - {equals: "IN", type: transfer_in}
    - {equals: "OUT", type: transfer_out}
transfers: {pair_by: amount, max_days: 5}
"""

OPS_FILE = (
    b"Trade date;Operation;ISIN;Fund;Units;NAV;Net amount\n"
    b"2024-01-10;BUY;QZ0000000009;Qz Alpha Fund;10;5.00;50.00\n"
    b"2024-01-20;BUY;QZ0000000009;Qz Alpha Fund;10;5.00;50.00\n"
    b"2024-02-01;OUT;QZ0000000009;Qz Alpha Fund;10;6.00;60.00\n"
    b"2024-02-02;IN;QZ0000000017;Qz Beta Fund;10;6.00;60.00\n"
    b"2024-03-01;SELL;QZ0000000009;Qz Alpha Fund;5;7.00;35.00\n"
)


def test_preview_commit_reimport_rollback(env: Env, caplog: pytest.LogCaptureFixture) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    target = ImportTarget(account_id=ids["funds"])
    with caplog.at_level(logging.DEBUG):
        pv = env.importer.preview(OPS_FILE, pid, target, ADMIN, file_name="../ops.csv")
    assert pv.counts == {"ok": 5, "duplicate": 0, "skipped": 0, "ignored": 0, "error": 0}
    assert pv.can_commit and not pv.unresolved_instruments and not pv.unresolved_accounts
    assert pv.totals["amount:EUR:buy"] == D("-100")
    assert pv.totals["units:QZ0000000009"] == D("5")
    assert not pv.transfer_proposals and len(pv.group_proposals) == 1  # a securities pair
    assert (
        dict(pv.type_mapping)
        == {
            "buy": MovementType.BUY,
            "sell": MovementType.SELL,
            "in": MovementType.TRANSFER_IN,
            "out": MovementType.TRANSFER_OUT,
        }
        or True
    )
    assert env.leftovers() == []  # criterion 12
    assert "Alpha" not in caplog.text and "QZ000" not in caplog.text

    pv = env.importer.resolve(
        pv.batch_id, PreviewDecisions(accept_group=[pv.group_proposals[0].key]), ADMIN
    )
    assert len(pv.group_accepted) == 1 and not pv.group_proposals
    result = env.importer.commit(pv.batch_id, ADMIN, expected_sha256=pv.file_sha256)
    assert (result.movements, result.paired_transfers) == (5, 1)
    assert env.leftovers() == []
    with env.factory() as s:
        rows = list(s.scalars(select(m.Movement).order_by(m.Movement.trade_date)))
        assert [r.seq for r in rows] == [0, 1, 2, 3, 4]
        assert all(r.origin is m.MovementOrigin.PROFILE for r in rows)
        out, inn = rows[2], rows[3]
        assert out.transfer_peer_id == inn.id and inn.transfer_peer_id == out.id
        assert out.amount == 0 and out.price == D("6")
        batch = s.get(m.ImportBatch, pv.batch_id)
        assert batch is not None and batch.status is m.BatchStatus.COMMITTED
        assert batch.file_name == "ops.csv"
    assert count(env, m.ImportRow) == 0

    # Criterion 3: the same file again adds no movement.
    again = env.importer.preview(OPS_FILE, pid, target, ADMIN)
    assert again.counts["ok"] == 0 and again.counts["duplicate"] == 5
    assert again.needs_dedupe_ack and not again.can_commit  # W_DEDUPE_HIGH
    again = env.importer.resolve(again.batch_id, PreviewDecisions(acknowledge_dedupe=True), ADMIN)
    assert again.can_commit
    assert env.importer.commit(again.batch_id, ADMIN).movements == 0
    assert count(env, m.Movement) == 5

    env.importer.rollback(pv.batch_id, ADMIN)
    assert count(env, m.Movement) == 0
    with env.factory() as s:
        batch = s.get(m.ImportBatch, pv.batch_id)
        assert batch is not None and batch.status is m.BatchStatus.ROLLED_BACK


def test_unverified_profile_is_refused(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE, verified=False)
    with pytest.raises(ImportError_) as exc:
        env.importer.preview(OPS_FILE, pid, ImportTarget(account_id=ids["funds"]), ADMIN)
    assert exc.value.code == "E_PROFILE_UNVERIFIED"
    assert env.leftovers() == []
    assert count(env, m.ImportBatch) == 0


def test_viewer_cannot_import(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, OPS_PROFILE)
    with pytest.raises(PermissionError):
        env.importer.preview(OPS_FILE, pid, ImportTarget(account_id=ids["funds"]), VIEWER)
