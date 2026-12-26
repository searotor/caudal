"""API keys of providers (SPEC 4.2, 7.2; THREAT_MODEL PRE-I2, PRE-S1; criterion 1e)."""

from __future__ import annotations

import asyncio
import io
import logging
import stat
import traceback
from datetime import date
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import SYSTEM_ACTOR, Actor, Role
from app.db import models as m
from app.logging import JsonFormatter
from app.prices import settings as cfg
from app.prices.keys import FileProviderKeyStore, KeyStoreError
from app.prices.service import SqlPriceService
from app.prices.types import ApiKey
from tests.prices.fakes import FakeMarket, Series, weekdays

SENTINEL = "SENTINEL-KEY-c0ffee-7731"
VIEWER = Actor(kind="user", id="3", role=Role.VIEWER)


def store(tmp_path: Path, factory: sessionmaker[Session]) -> FileProviderKeyStore:
    return FileProviderKeyStore(tmp_path, factory, secrets_dir=tmp_path / "no-secrets")


def test_file_is_0600_and_holds_only_keyed_providers(
    tmp_path: Path, factory: sessionmaker[Session]
) -> None:
    ks = store(tmp_path, factory)
    ks.set("eodhd", ApiKey(SENTINEL), SYSTEM_ACTOR)
    assert stat.S_IMODE(ks.path.stat().st_mode) == 0o600
    assert ks.get("eodhd") == ApiKey(SENTINEL)
    assert ks.is_set("eodhd")[0]
    with pytest.raises(KeyStoreError):
        ks.set("yahoo", ApiKey(SENTINEL), SYSTEM_ACTOR)  # needs no key
    with pytest.raises(KeyStoreError):
        ks.set("eodhd", ApiKey("short"), SYSTEM_ACTOR)
    with pytest.raises(PermissionError):
        ks.set("eodhd", ApiKey(SENTINEL), VIEWER)
    ks.set("eodhd", None, SYSTEM_ACTOR)
    assert ks.get("eodhd") is None


def test_docker_secret_takes_precedence(tmp_path: Path, factory: sessionmaker[Session]) -> None:
    secrets_dir = tmp_path / "secrets"
    secrets_dir.mkdir()
    (secrets_dir / "caudal_eodhd").write_text("outside-key-12345\n")
    ks = FileProviderKeyStore(tmp_path, factory, secrets_dir=secrets_dir)
    ks.set("eodhd", ApiKey(SENTINEL), SYSTEM_ACTOR)
    assert ks.get("eodhd") == ApiKey("outside-key-12345")
    assert ks.managed_outside("eodhd")


def test_corrupt_file_error_does_not_echo_the_key(
    tmp_path: Path, factory: sessionmaker[Session]
) -> None:
    (tmp_path / "provider_keys.json").write_text(
        '{"keys": {"eodhd": {"key": "' + SENTINEL + '", "set_at": 1, "x": 2}}}'
    )
    with pytest.raises(KeyStoreError) as e:
        store(tmp_path, factory).get("eodhd")
    assert SENTINEL not in "".join(traceback.format_exception(e.value))


def test_sentinel_key_never_leaks(tmp_path: Path, factory: sessionmaker[Session]) -> None:
    """Logs (httpx/httpcore at DEBUG), audit_log, exceptions and the database never hold it."""
    ks = store(tmp_path, factory)
    ks.set("eodhd", ApiKey(SENTINEL), SYSTEM_ACTOR)
    with factory.begin() as s:
        cfg.enable_provider(s, "eodhd", SYSTEM_ACTOR)
        ins = m.Instrument(
            isin="QZFIC0000014", name="Invented", kind="fund", asset_class="equity", currency="EUR"
        )
        s.add(ins)
        s.flush()
        ins_id = ins.id
    days = weekdays(date(2025, 12, 1), date(2025, 12, 12))
    from decimal import Decimal

    mk = FakeMarket(
        eodhd={
            "QZFIC0000014.EUFUND": Series(
                "EUR", {d: Decimal("10") for d in days}, isin="QZFIC0000014"
            )
        }
    )
    calls = 0

    def flaky(req: httpx.Request) -> httpx.Response | None:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("failure for " + str(req.url), request=req)
        if calls == 2:
            return httpx.Response(500, text="error echoing " + str(req.url))
        return None

    mk.override = flaky
    buffer = io.StringIO()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(JsonFormatter())
    plain = io.StringIO()
    plain_handler = logging.StreamHandler(plain)  # raw messages with args, worst case
    root = logging.getLogger()
    root.addHandler(handler)
    root.addHandler(plain_handler)
    old = root.level
    root.setLevel(logging.DEBUG)
    names = ("httpx", "httpcore", "httpcore.http11", "httpcore.connection")
    for n in names:
        logging.getLogger(n).setLevel(logging.DEBUG)
    try:
        svc = SqlPriceService(factory, mk.client(), ks, today=lambda: date(2025, 12, 12))
        asyncio.run(svc.resolve_source(ins_id, "eodhd", SYSTEM_ACTOR))
        svc.confirm_source(ins_id, "eodhd", "QZFIC0000014.EUFUND", 1, SYSTEM_ACTOR)
        with factory.begin() as s:
            s.get(m.Instrument, ins_id).watch = True  # type: ignore[union-attr]
        report = asyncio.run(svc.refresh(date(2025, 12, 12)))
    finally:
        root.removeHandler(handler)
        root.removeHandler(plain_handler)
        root.setLevel(old)
        for n in names:
            logging.getLogger(n).setLevel(logging.WARNING)
    assert any(r.url.params.get("api_token") == SENTINEL for r in mk.requests)  # it was used
    assert SENTINEL not in buffer.getvalue()
    assert SENTINEL not in plain.getvalue()
    assert SENTINEL not in repr(report)
    with factory() as s:
        for (detail,) in s.execute(select(m.AuditLog.detail)):
            assert detail is None or SENTINEL not in detail
        dump = "\n".join(s.connection().connection.iterdump())  # type: ignore[attr-defined]
        assert SENTINEL not in dump
        assert (
            s.execute(
                text("SELECT count(*) FROM audit_log WHERE action LIKE 'provider_secret.%'")
            ).scalar()
            == 1
        )
