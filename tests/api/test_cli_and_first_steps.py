"""CLI hardening (never root, database check, disabled users) and the first steps checklist."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app import cli
from app.api.services import first_steps_status
from app.auth.passwords import Argon2PasswordHasher
from app.core.types import MovementType
from app.db import models as m
from tests.api.conftest import PASSWORD, Harness

JSON = {"Accept": "application/json"}
D = Decimal


# ------------------------------------------------------------------------------- root


def test_cli_as_root_reexecs_through_drop_sh(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    script = tmp_path / "drop.sh"
    script.write_text("#!/bin/sh\n")
    calls: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(cli.os, "geteuid", lambda: 0)
    monkeypatch.setattr(cli, "DROP_SCRIPT", script)
    monkeypatch.setattr(cli.os, "execv", lambda path, argv: calls.append((path, list(argv))))
    monkeypatch.setattr(cli.sys, "argv", ["cli", "revoke-sessions"])
    cli.main(["revoke-sessions"], {"CAUDAL_DATA_DIR": str(tmp_path / "none")})
    assert calls and calls[0][0] == str(script)
    assert calls[0][1][-3:] == ["-m", "app.cli", "revoke-sessions"]


def test_cli_as_root_without_drop_sh_refuses(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(cli.os, "geteuid", lambda: 0)
    monkeypatch.setattr(cli, "DROP_SCRIPT", tmp_path / "missing.sh")
    assert cli.main(["revoke-sessions"], {"CAUDAL_DATA_DIR": str(tmp_path)}) == 2
    err = capsys.readouterr().err
    assert (
        "E_CLI_ROOT" in err
        and "docker exec <container> /opt/caudal/drop.sh python -m app.cli" in err
    )


# ------------------------------------------------------------------------- database check


def test_cli_missing_database_is_a_closed_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["revoke-sessions"], {"CAUDAL_DATA_DIR": str(tmp_path)}) == 2
    assert capsys.readouterr().err.strip() == "E_NO_DATABASE"


def test_cli_corrupt_database_is_a_closed_code(
    standalone: Harness, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    root = tmp_path / "bad"
    root.mkdir()
    (root / "caudal.db").write_bytes(b"this is not a database" * 100)
    (root / "pepper.key").write_bytes(b"p" * 32)
    from app.db.datadir import data_paths

    paths = data_paths(root)
    assert paths.db.is_file() and paths.pepper_key.is_file()
    assert cli.main(["revoke-sessions"], {"CAUDAL_DATA_DIR": str(root)}) == 2
    captured = capsys.readouterr()
    assert (
        captured.err.strip().splitlines()[-1] == "E_DB_CORRUPT" and "Traceback" not in captured.err
    )


def test_cli_unmigrated_database_is_a_closed_code(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import sqlite3

    root = tmp_path / "old"
    root.mkdir()
    sqlite3.connect(root / "caudal.db").close()  # empty: no Alembic revision
    (root / "pepper.key").write_bytes(b"p" * 32)
    assert cli.main(["revoke-sessions"], {"CAUDAL_DATA_DIR": str(root)}) == 2
    captured = capsys.readouterr()
    assert (
        captured.err.strip().splitlines()[-1] == "E_DB_MIGRATION"
        and "Traceback" not in captured.err
    )


# ---------------------------------------------------------------------- disabled users


def _fast(monkeypatch: pytest.MonkeyPatch) -> None:
    real = Argon2PasswordHasher
    monkeypatch.setattr(
        cli,
        "Argon2PasswordHasher",
        lambda pepper: real(b"p" * 32, time_cost=1, memory_cost=8, parallelism=1),
    )


def test_cli_reset_of_a_disabled_user_needs_enable(
    standalone: Harness, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    _fast(monkeypatch)
    env = {"CAUDAL_DATA_DIR": str(standalone.services.paths.root)}
    users = standalone.services.users
    assert users is not None
    from app.core.types import Actor, Role

    users.set_disabled(Actor("user", "1", Role.ADMIN), 2, True)  # bob
    capsys.readouterr()
    assert cli.main(["reset-password", "bob"], env) == 1
    out = capsys.readouterr()
    assert out.err.strip().splitlines()[-1] == "E_USER_DISABLED" and out.out == ""
    with standalone.services.factory() as s:
        assert s.scalar(select(m.AppUser.disabled).where(m.AppUser.username == "bob")) is True
    assert cli.main(["reset-password", "bob", "--enable"], env) == 0
    assert len(capsys.readouterr().out.strip()) >= 16
    with standalone.services.factory() as s:
        assert s.scalar(select(m.AppUser.disabled).where(m.AppUser.username == "bob")) is False
        rows = list(
            s.scalars(
                select(m.AuditLog)
                .where(
                    m.AuditLog.actor_kind == "system",
                    m.AuditLog.action.in_(["user.disable", "password.reset"]),
                )
                .order_by(m.AuditLog.id)
            )
        )
    assert [r.action for r in rows] == ["user.disable", "password.reset"]
    assert json.loads(rows[0].detail or "{}") == {"disabled": False, "via": "cli"}


# -------------------------------------------------------------------- guest failed logins


def test_guest_sees_the_failed_sign_in_count(standalone: Harness) -> None:
    from starlette.testclient import TestClient

    def post(client: TestClient, password: str) -> int:
        return client.post(
            "/login",
            json={"username": "carol", "password": password},
            headers={"X-CSRF-Token": standalone.services.csrf.issue("anonymous"), **JSON},
        ).status_code

    def clear_delay() -> None:  # the retry delay after a failure is not what is tested here
        with standalone.services.factory.begin() as s:
            for u in s.scalars(select(m.AppUser)):
                u.next_attempt_at = None

    def fresh(ip: str) -> TestClient:
        return TestClient(
            standalone.app,
            base_url="https://localhost",
            headers={"Origin": "https://localhost"},
            client=(ip, 7),
            raise_server_exceptions=False,
        )

    assert post(fresh("10.8.0.1"), "wrong password") == 401
    clear_delay()
    client = fresh("10.8.0.2")  # another address: the per-address delay does not apply
    assert post(client, PASSWORD) == 200
    body = client.get("/", headers=JSON).json()
    assert body["previous_failed_logins"] == 1
    assert set(body) <= {
        "app_name", "version", "display_name", "locale", "message",
        "previous_failed_logins", "credential_changes",
    }  # fmt: skip
    again = client.get("/", headers=JSON).json()
    assert "previous_failed_logins" not in again  # shown once
    # and the HTML page renders it for a guest
    assert post(fresh("10.8.0.3"), "nope nope nope") == 401
    clear_delay()
    client2 = fresh("10.8.0.4")
    assert post(client2, PASSWORD) == 200
    page = client2.get("/", headers={"Accept": "text/html"})
    assert page.status_code == 200 and 'id="failed-logins-notice"' in page.text


# ----------------------------------------------------------------------- first steps rules


def _steps(h: Harness) -> dict[str, Any]:
    return first_steps_status(h.services.factory, h.services.reconciler)["steps"]  # type: ignore[no-any-return]


def _base(h: Harness) -> dict[str, int]:
    with h.services.factory.begin() as s:
        inst = m.Institution(name="Invented Bank")
        s.add(inst)
        s.flush()
        acc = m.Account(
            institution_id=inst.id,
            name="Invented account",
            type=m.AccountType.BROKERAGE,
            currency="EUR",
            cash_tracking=True,
            counts_as_liquidity=False,
        )
        fund = m.Instrument(
            isin="XX0000000001", name="Invented fund", kind="fund",
            asset_class="equity", currency="EUR",
        )  # fmt: skip
        s.add_all([acc, fund])
        s.flush()
        return {"account": acc.id, "fund": fund.id}


def test_step_1_structure_and_2_movements(standalone: Harness) -> None:
    before = _steps(standalone)
    assert not before["institutions"]["done"] and not before["movements"]["done"]
    ids = _base(standalone)
    assert _steps(standalone)["accounts"]["done"] and not _steps(standalone)["movements"]["done"]
    with standalone.services.factory.begin() as s:
        s.add(
            m.Movement(
                account_id=ids["account"], type=MovementType.CONTRIBUTION,
                trade_date=date(2024, 1, 2), amount=D("10"), currency="EUR",
                origin=m.MovementOrigin.MANUAL,
            )
        )  # fmt: skip
    assert _steps(standalone)["movements"]["done"]


def test_step_3_opening_requires_an_opening_movement(standalone: Harness) -> None:
    ids = _base(standalone)
    with standalone.services.factory.begin() as s:
        s.add(
            m.Movement(
                account_id=ids["account"], type=MovementType.CONTRIBUTION,
                trade_date=date(2024, 1, 2), amount=D("10"), currency="EUR",
                origin=m.MovementOrigin.MANUAL,
            )
        )  # fmt: skip
    assert not _steps(standalone)["opening"]["done"]
    with standalone.services.factory.begin() as s:
        s.add(
            m.Movement(
                account_id=ids["account"], type=MovementType.ADJUSTMENT,
                trade_date=date(2024, 1, 1), amount=D("5"), currency="EUR",
                origin=m.MovementOrigin.RECONCILIATION, reconciliation_kind="opening",
            )
        )  # fmt: skip
    assert _steps(standalone)["opening"]["done"]


def test_step_4_price_sources_confirmed(standalone: Harness) -> None:
    ids = _base(standalone)  # one auto instrument without a source
    assert _steps(standalone)["price_sources"] == {"count": 1, "done": False}
    with standalone.services.factory.begin() as s:
        s.add(
            m.InstrumentPriceSource(
                instrument_id=ids["fund"], provider="yahoo", provider_symbol="QZ1.DE",
                priority=1, enabled=True,
            )
        )  # fmt: skip
    assert not _steps(standalone)["price_sources"]["done"]  # present but not confirmed
    with standalone.services.factory.begin() as s:
        src = s.get(m.InstrumentPriceSource, (ids["fund"], "yahoo"))
        assert src is not None
        src.confirmed_at = "2024-01-02T00:00:00Z"
        src.confirmed_by = "tester"
    assert _steps(standalone)["price_sources"]["done"]
    with standalone.services.factory.begin() as s:
        fund = s.get(m.Instrument, ids["fund"])
        assert fund is not None
        fund.pricing = m.Pricing.MANUAL
        src = s.get(m.InstrumentPriceSource, (ids["fund"], "yahoo"))
        assert src is not None
        src.confirmed_at = None
    assert _steps(standalone)["price_sources"]["done"]  # manual instruments are not pending


def test_step_5_reconciliation_latest_snapshot_ok_or_reviewed(standalone: Harness) -> None:
    ids = _base(standalone)
    assert not _steps(standalone)["reconciliation"]["done"]  # no snapshots yet
    with standalone.services.factory.begin() as s:
        snap = m.PositionSnapshot(account_id=ids["account"], as_of=date(2024, 3, 1), complete=True)
        s.add(snap)
        s.flush()
        s.add(
            m.DeclaredPosition(
                snapshot_id=snap.id, instrument_id=ids["fund"], units=D("3"), currency="EUR"
            )
        )
        sid = snap.id
    steps = _steps(standalone)
    assert steps["reconciliation"] == {"count": 1, "done": False}  # a pending difference
    with standalone.services.factory.begin() as s:
        row = s.get(m.PositionSnapshot, sid)
        assert row is not None
        row.reviewed_at = "2024-03-02T00:00:00Z"
    assert _steps(standalone)["reconciliation"]["done"]


def test_welcome_route_exposes_the_rules_and_denies_non_admins(standalone: Harness) -> None:
    _base(standalone)
    r = standalone.call("admin", "GET", "/welcome", headers=JSON)
    assert r.status_code == 200
    steps = r.json()["steps"]
    assert {"opening", "price_sources", "reconciliation"} <= set(steps)
    assert standalone.call("viewer", "GET", "/welcome", headers=JSON).status_code == 403
    assert standalone.call("guest", "GET", "/welcome", headers=JSON).status_code == 403
    assert standalone.call("anon", "GET", "/welcome", headers=JSON).status_code in (401, 403)
