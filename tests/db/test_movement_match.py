"""Migration 0008 and the schema of `movement_match` (SPEC 4.2, 6.6): invented data only."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import MovementType
from app.db import models as m
from app.db.audit import AuditAction
from app.db.engine import alembic_config, create_db_engine
from tests.db import factories as f

D = Decimal
_TS = "2024-01-01T00:00:00Z"
_ORIG = '{"legs": []}'
_KEY = "a" * 64


def _ids(s: Session) -> tuple[int, int, int]:
    acc = f.account(s, f.institution(s))
    out = f.movement(s, acc, type=MovementType.WITHDRAWAL, amount=D(-100))
    inc = f.movement(s, acc, type=MovementType.CONTRIBUTION, amount=D(100))
    other = f.movement(s, acc, type=MovementType.CONTRIBUTION, amount=D(7))
    return out.id, inc.id, other.id


def _insert(engine: Engine, **kw: Any) -> None:
    values: dict[str, Any] = {
        "kind": "transfer",
        "status": "dismissed",
        "action": None,
        "first_id": 1,
        "second_id": 2,
        "original": None,
        "created_at": _TS,
        "created_by": "system",
    }
    values.update(kw)
    cols = ", ".join(values)
    marks = ", ".join(f":{k}" for k in values)
    with engine.begin() as c:
        c.execute(text(f"INSERT INTO movement_match ({cols}) VALUES ({marks})"), values)  # noqa: S608  # nosec B608


@pytest.fixture
def seeded(engine: Engine, factory: sessionmaker[Session]) -> Engine:
    with factory.begin() as s:
        _ids(s)
    return engine


def test_0008_up_and_down_keeps_older_data(tmp_path: Path) -> None:
    engine = create_db_engine(tmp_path / "d.db")
    cfg = alembic_config(engine)
    command.upgrade(cfg, "0007")
    with engine.connect() as c:
        assert not c.execute(
            text("SELECT 1 FROM sqlite_master WHERE name = 'movement_match'")
        ).all()
    command.upgrade(cfg, "0008")
    with engine.connect() as c:
        idx = {
            r[0]
            for r in c.execute(
                text(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'index' AND tbl_name = 'movement_match'"
                )
            )
        }
    assert {
        "ux_match_dismissed",
        "ux_match_charge_applied",
        "ix_match_second",
        "ix_match_batch",
        "ix_match_absorbed_batch",
        "ix_match_tombstone",
    } <= idx
    command.downgrade(cfg, "0007")
    with engine.connect() as c:
        assert not c.execute(
            text("SELECT 1 FROM sqlite_master WHERE name = 'movement_match'")
        ).all()
    command.upgrade(cfg, "head")
    engine.dispose()


def test_valid_rows_are_accepted(seeded: Engine) -> None:
    _insert(seeded)  # dismissed transfer
    _insert(seeded, kind="transfer", status="applied", original=_ORIG, first_id=1, second_id=2)
    _insert(  # charge dismissed: the statement line is second_id
        seeded, kind="charge", status="dismissed", first_id=3, second_id=1
    )
    _insert(  # charge applied: no second_id, an action and a tombstone
        seeded,
        kind="charge",
        status="applied",
        action="link",
        first_id=3,
        second_id=None,
        original=_ORIG,
        absorbed_dedupe_key=_KEY,
    )
    with seeded.connect() as c:
        assert c.execute(text("SELECT count(*) FROM movement_match")).scalar_one() == 4


@pytest.mark.parametrize(
    "overrides",
    [
        {"kind": "other"},
        {"status": "pending"},
        {
            "status": "applied",
            "kind": "charge",
            "action": "merge",
            "second_id": None,
            "original": _ORIG,
        },
        # action only on an applied charge
        {
            "kind": "charge",
            "status": "applied",
            "action": None,
            "second_id": None,
            "original": _ORIG,
        },
        {"kind": "transfer", "status": "applied", "action": "link", "original": _ORIG},
        {"kind": "charge", "status": "dismissed", "action": "ignore"},
        # second_id rules
        {"kind": "transfer", "second_id": None},
        {"kind": "charge", "status": "dismissed", "second_id": None},
        {"kind": "charge", "status": "applied", "action": "ignore", "original": _ORIG},
        # original iff applied, valid JSON, at most 8 KiB
        {"status": "applied", "original": None},
        {"status": "dismissed", "original": _ORIG},
        {"status": "applied", "original": "not json"},
        {"status": "applied", "original": '{"x": "' + "y" * 8200 + '"}'},
        # tombstone format
        {"absorbed_dedupe_key": "A" * 64},
        {"absorbed_dedupe_key": "a" * 63},
    ],
)
def test_check_constraints_reject(seeded: Engine, overrides: dict[str, Any]) -> None:
    with pytest.raises(IntegrityError):
        _insert(seeded, **overrides)


def test_dismissal_is_unique_per_kind_and_pair(seeded: Engine) -> None:
    _insert(seeded)
    with pytest.raises(IntegrityError):
        _insert(seeded)
    _insert(seeded, kind="charge", first_id=1, second_id=2)  # other kind: allowed
    _insert(seeded, first_id=2, second_id=1)  # other order is another pair
    # an applied row of the same pair does not collide with the dismissal
    _insert(seeded, status="applied", original=_ORIG)


def test_one_applied_charge_per_operation(seeded: Engine) -> None:
    kw: dict[str, Any] = {
        "kind": "charge",
        "status": "applied",
        "action": "ignore",
        "first_id": 3,
        "second_id": None,
        "original": _ORIG,
    }
    _insert(seeded, **kw)
    with pytest.raises(IntegrityError):
        _insert(seeded, **{**kw, "action": "link"})
    _insert(seeded, **{**kw, "first_id": 1})


def test_foreign_keys_and_cascade(seeded: Engine) -> None:
    with pytest.raises(IntegrityError):
        _insert(seeded, first_id=999)
    _insert(seeded)
    _insert(seeded, kind="charge", first_id=3, second_id=1)
    with seeded.begin() as c:
        c.execute(text("DELETE FROM movement WHERE id = 2"))  # second leg of the first row
    with seeded.connect() as c:
        assert c.execute(text("SELECT count(*) FROM movement_match")).scalar_one() == 1
    with seeded.begin() as c:
        c.execute(text("DELETE FROM movement WHERE id = 1"))  # cascades through first/second
    with seeded.connect() as c:
        assert c.execute(text("SELECT count(*) FROM movement_match")).scalar_one() == 0


def test_batch_foreign_keys_restrict(seeded: Engine) -> None:
    with pytest.raises(IntegrityError):
        _insert(seeded, import_batch_id=999)
    with pytest.raises(IntegrityError):
        _insert(
            seeded,
            kind="charge",
            status="applied",
            action="link",
            first_id=3,
            second_id=None,
            original=_ORIG,
            absorbed_batch_id=999,
        )


def test_orm_roundtrip_and_audit(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        a, b, _ = _ids(s)
        s.add(
            m.MovementMatch(
                kind=m.MatchKind.TRANSFER,
                status=m.MatchStatus.APPLIED,
                first_id=a,
                second_id=b,
                original=_ORIG,
                created_by="system",
            )
        )
    with factory() as s:
        row = s.scalars(select(m.MovementMatch)).one()
        assert (row.kind, row.status, row.action) == (
            m.MatchKind.TRANSFER,
            m.MatchStatus.APPLIED,
            None,
        )
        assert row.created_at
        actions = {r.action for r in s.scalars(select(m.AuditLog))}
    assert AuditAction.MOVEMENT_MATCH_CREATE.value in actions
    assert {"match.apply", "match.undo", "match.dismiss", "match.restore"} == {
        AuditAction.MATCH_APPLY.value,
        AuditAction.MATCH_UNDO.value,
        AuditAction.MATCH_DISMISS.value,
        AuditAction.MATCH_RESTORE.value,
    }
