"""Regressions of the fourth security audit of 1.0.0rc3. Invented data only."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import sqlite3
from collections.abc import AsyncIterator, Iterator
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest
import yaml
from sqlalchemy import func, select

from app.api.routes.settings_routes import _WIPE_ORDER, WIPE_KEPT
from app.auth.modes import Mode
from app.db import models as m
from app.db import premigrate
from app.db.datadir import DataDirError, prepare_data_dir, record_key_checks
from app.db.engine import create_db_engine, make_session_factory, truncate_wal
from app.imports.pp.reader import read_pp_workbook
from app.imports.types import ImportError_, Limits
from app.mqtt import supervisor
from tests.api.conftest import Harness, build_harness
from tests.api.test_loan_previews import JSON

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield harness
    harness.services.engine.dispose()


def _wipe(h: Harness) -> int:
    body = {"confirmation": "confirm"}
    return h.call("admin", "POST", "/settings/wipe", json_body=body, headers=JSON).status_code


def _pending(h: Harness) -> str | None:
    with h.services.factory() as session:
        row = session.get(m.Setting, premigrate.PENDING_KEY)
        return None if row is None else row.value


# ------------------------------------------------- R4-1: a data folder that is a link or not ours


def test_the_total_deletion_completes_when_data_is_a_link(tmp_path: Path) -> None:
    (tmp_path / "real").mkdir()
    (tmp_path / "data").symlink_to(tmp_path / "real")
    h = build_harness(tmp_path / "data", Mode.STANDALONE)
    (tmp_path / "real" / "caudal.db.restoring").write_bytes(b"x")
    assert _wipe(h) == 200
    assert _pending(h) is None
    assert not (tmp_path / "real" / "caudal.db.restoring").exists()
    h.services.engine.dispose()


def test_the_total_deletion_completes_when_data_has_another_owner(h: Harness) -> None:
    other = os.geteuid() + 1
    with patch.object(premigrate.os, "geteuid", return_value=other):
        assert _wipe(h) == 200
    assert _pending(h) is None


# ------------------------------------------------------------ I-1: files left at the wipe


def test_a_file_left_at_the_wipe_is_deleted_whatever_its_date(h: Harness) -> None:
    folder = h.services.paths.root / "snapshot"
    folder.mkdir(mode=0o700)
    left = folder / "caudal.db"
    left.write_bytes(b"deleted data")
    future = left.stat().st_mtime_ns + 3600 * 10**9  # the clock was ahead when it was written
    os.utime(left, ns=(future, future))
    real = os.unlink

    def refuse(name: str, *, dir_fd: int | None = None) -> None:
        if name == "caudal.db":
            raise PermissionError(1, "denied")
        real(name, dir_fd=dir_fd)

    with patch.object(premigrate.os, "unlink", refuse):
        assert _wipe(h) == 409
    assert '"caudal.db"' in str(_pending(h))
    later = folder / "caudal.db.partial"
    later.write_bytes(b"new")
    os.utime(later, ns=(future, future))  # not seen at the wipe: its date still protects it
    premigrate.retry_pending_removal(h.services.factory, h.services.paths.db)
    assert not left.exists() and later.exists()
    assert _pending(h) is None


# ----------------------------------------------------------------- L-2: a busy checkpoint


def test_a_busy_database_is_reported_and_retried(h: Harness) -> None:
    db = h.services.paths.db
    with closing(sqlite3.connect(db, isolation_level=None)) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM setting").fetchone()
        assert _wipe(h) == 409
        assert '"left":[]' in str(_pending(h))
        assert truncate_wal(h.services.factory) is False
        premigrate.retry_pending_removal(h.services.factory, db)
        assert _pending(h) is not None
        reader.execute("COMMIT")
    premigrate.retry_pending_removal(h.services.factory, db)
    assert _pending(h) is None


# ------------------------------------------------------------ I-2: what the deletion keeps


def test_every_model_is_deleted_or_kept_on_purpose() -> None:
    seen, todo = set(), list(m.Base.__subclasses__())
    while todo:
        cls = todo.pop()
        if getattr(cls, "__tablename__", None):
            seen.add(cls.__name__)
        todo.extend(cls.__subclasses__())
    wiped = {model.__name__ for model in _WIPE_ORDER}
    assert not wiped & WIPE_KEPT
    assert seen >= WIPE_KEPT
    assert seen - wiped - WIPE_KEPT == set()
    order = list(_WIPE_ORDER)
    assert order.index(m.Deposit) < order.index(m.Movement) < order.index(m.Account)


def test_the_rules_of_a_country_stay(h: Harness) -> None:
    def rules() -> int:
        with h.services.factory() as session:
            count = select(func.count()).select_from(m.WithholdingRule)
            return int(session.scalar(count) or 0)

    countries = rules()
    assert countries > 0
    bank = h.call(
        "admin", "POST", "/institutions", json_body={"name": "Banco Inventado"}, headers=JSON
    ).json()["id"]
    account = h.call(
        "admin",
        "POST",
        "/accounts",
        json_body={"institution_id": bank, "name": "Cuenta", "type": "current", "currency": "EUR"},
        headers=JSON,
    ).json()["id"]
    rule = {
        "account_id": account,
        "kind": "interest",
        "effective_from": "2026-01-01",
        "brackets": [{"from_amount": "0", "rate_pct": "10"}],
    }
    added = h.call("admin", "POST", "/settings/taxes", json_body=rule, headers=JSON)
    assert added.status_code == 200, added.text
    assert rules() == countries + 1
    assert _wipe(h) == 200
    assert rules() == countries


# ------------------------------------------------------------- I-3: a deadline for the query


def test_a_slow_supervisor_answer_is_dropped(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    class Drip(httpx.AsyncByteStream):
        read = 0

        async def __aiter__(self) -> AsyncIterator[bytes]:
            for _ in range(100):
                self.read += 1
                await asyncio.sleep(0.05)
                yield b" "

    stream = Drip()
    monkeypatch.setenv("SUPERVISOR_TOKEN", "token-value")
    monkeypatch.setattr(supervisor, "DEADLINE_SECONDS", 0.2)
    transport = httpx.MockTransport(lambda _r: httpx.Response(200, stream=stream))
    assert supervisor.SupervisorClient(transport).mqtt_credentials() is None
    assert 0 < stream.read < 100
    assert "MQTT_SUPERVISOR_E_UNREACHABLE" in caplog.text


# ------------------------------------------------------------- I-4, I-5: closed codes


def test_a_key_that_cannot_be_read_is_a_closed_code(tmp_path: Path) -> None:
    denied = PermissionError(13, "denied")
    paths = prepare_data_dir(tmp_path / "d")
    engine = create_db_engine(paths.db)
    with engine.begin() as conn:
        m.Base.metadata.tables["setting"].create(conn)
    with patch.object(Path, "read_bytes", side_effect=denied), pytest.raises(DataDirError) as info:
        record_key_checks(make_session_factory(engine), paths)
    assert info.value.code == "E_KEY_INVALID"
    engine.dispose()


def test_an_xml_encoding_expat_cannot_take_is_a_closed_code() -> None:
    data = b'<?xml version="1.0" encoding="utf-7"?><client></client>'
    with pytest.raises(ImportError_):
        read_pp_workbook(data, Limits())


# ------------------------------------------------------------ reviewer I-1: the key check


def test_the_key_check_is_not_a_password_prehash(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "data", Mode.STANDALONE)
    root = h.services.paths.root
    with h.services.factory.begin() as session:
        session.add(m.Setting(key="key_check.pepper", value=json.dumps("0" * 64)))
    record_key_checks(h.services.factory, h.services.paths)
    with h.services.factory() as session:
        assert session.get(m.Setting, "key_check.pepper") is None
        row = session.get(m.Setting, "key_check2.pepper")
        assert row is not None
        stored = json.loads(row.value)
    pepper = (root / "pepper.key").read_bytes()
    assert stored == hashlib.sha256(b"caudal-key-check\0" + pepper).hexdigest()
    for message in (b"caudal-key-check", b"caudal-key-check\0"):
        assert stored != hmac.new(pepper, message, hashlib.sha256).hexdigest()
    h.services.engine.dispose()


# ------------------------------------------------------------ docs and add-on configuration


def test_the_add_on_requires_a_fixed_home_assistant_and_says_what_it_can_reach() -> None:
    config = yaml.safe_load((ROOT / "addon/config.yaml").read_text())
    assert config["homeassistant"] == "2026.7.0"
    for path, words in (
        (
            "docs/user/en/15-privacy-security.md",
            ("obtain its credentials and publish to it", "compose example"),
        ),
        (
            "docs/user/es/15-privacy-security.md",
            ("obtener sus credenciales y publicar en él", "ejemplo de compose"),
        ),
        ("docs/user/en/01-installation.md", ("2026.7.0",)),
        ("docs/user/es/01-installation.md", ("2026.7.0",)),
        ("addon/DOCS.md", ("answers only requests", "solo responde a las peticiones")),
        ("docs/THREAT_MODEL.md", ("Residual de reloj", "tests/api/test_rc3_export_tables.py")),
    ):
        text = " ".join((ROOT / path).read_text().split())
        for expected in words:
            assert expected in text, path
    assert "no incluye la tabla de reglas" not in (ROOT / "docs/THREAT_MODEL.md").read_text()
