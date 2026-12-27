"""Fixtures of the HTTP tests: one application per mode, with identities of every level."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from app.api.app import create_app
from app.api.config import AppConfig
from app.api.services import Services
from app.auth.modes import AddonOptions, Mode, TlsMode
from app.auth.passwords import Argon2PasswordHasher
from app.core.types import Actor, Role
from app.db import models as m
from app.prices.http import GuardedHttpClient
from app.prices.registry import allowed_hosts

PASSWORD = "correct horse battery staple 42"
PROXY = ("172.30.32.2", 40000)
HA_IDS = {
    "admin": "a" * 32,
    "viewer": "b" * 32,
    "guest": "c" * 32,
}
HA_NAMES = {"admin": "alice", "viewer": "bob", "guest": "carol"}


def offline_http() -> GuardedHttpClient:
    """A price client whose network is a stub: no test ever reaches the Internet."""

    async def no_sleep(_seconds: float) -> None:
        return None

    return GuardedHttpClient(
        allowed_hosts(),
        transport=httpx.MockTransport(lambda _request: httpx.Response(503)),
        sleep=no_sleep,
        retries=0,
    )


def offline_catalog_http() -> GuardedHttpClient:
    """The catalog client of the tests: GitHub is a stub that answers 503."""
    return GuardedHttpClient(
        {"community_catalog": frozenset({"raw.githubusercontent.com"})},
        transport=httpx.MockTransport(lambda _request: httpx.Response(503)),
        pause=(0, 0),
        retries=0,
    )


def fast_hasher(pepper: bytes = b"p" * 32) -> Argon2PasswordHasher:
    return Argon2PasswordHasher(pepper, time_cost=1, memory_cost=8, parallelism=1)


@dataclass
class Harness:
    mode: Mode
    app: FastAPI
    services: Services
    clients: dict[str, TestClient] = field(default_factory=dict)
    csrf_identity: dict[str, str] = field(default_factory=dict)

    def token(self, who: str) -> str:
        return self.services.csrf.issue(self.csrf_identity.get(who, "anonymous"))

    def call(
        self,
        who: str,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        data: Any = None,
        files: Any = None,
        csrf: bool = True,
        headers: dict[str, str] | None = None,
    ) -> Any:
        client = self.clients[who]
        sent = dict(headers or {})
        if method != "GET" and csrf:
            sent.setdefault("X-CSRF-Token", self.token(who))
        if self.mode is Mode.INGRESS and who in HA_IDS:
            sent.update(ha_headers(who))
        return client.request(method, path, json=json_body, data=data, files=files, headers=sent)


def ha_headers(who: str) -> dict[str, str]:
    return {
        "X-Remote-User-Id": HA_IDS[who],
        "X-Remote-User-Name": HA_NAMES[who],
        "X-Remote-User-Display-Name": HA_NAMES[who].title(),
        "X-Ingress-Path": "/api/hassio_ingress/abcDEF123",
    }


def _config(tmp: Path, mode: Mode, **kw: Any) -> AppConfig:
    if mode is Mode.INGRESS:
        return AppConfig(
            mode=mode, data_dir=tmp, addon_options=AddonOptions(admins=("alice",)), **kw
        )
    return AppConfig(mode=mode, data_dir=tmp, **kw)


def build_harness(
    tmp: Path,
    mode: Mode,
    *,
    db_source: Path | None = None,
    app_options: dict[str, Any] | None = None,
    **kw: Any,
) -> Harness:
    """Build the application and its identities; the process umask is left as it was."""
    import os

    previous = os.umask(0o022)
    os.umask(previous)
    try:
        return _build_harness(tmp, mode, db_source=db_source, app_options=app_options, **kw)
    finally:
        os.umask(previous)


def _build_harness(
    tmp: Path,
    mode: Mode,
    *,
    db_source: Path | None = None,
    app_options: dict[str, Any] | None = None,
    **kw: Any,
) -> Harness:
    if db_source is not None:  # a copy of an existing database (the demo)
        tmp.mkdir(parents=True, exist_ok=True)
        src = sqlite3.connect(db_source)
        dst = sqlite3.connect(tmp / "caudal.db")
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    config = _config(tmp, mode, **kw)
    options = {
        "http": offline_http(),
        "catalog_http": offline_catalog_http,
        **(app_options or {}),
    }
    app = create_app(config, hasher=fast_hasher(), **options)
    services: Services = app.state.services
    h = Harness(mode, app, services)
    if mode is Mode.INGRESS:
        for who in HA_IDS:
            client = TestClient(app, client=PROXY, raise_server_exceptions=False)
            h.clients[who] = client
            h.csrf_identity[who] = HA_IDS[who]
        # first accesses: alice binds to the option and becomes admin; carol stays guest
        h.call("admin", "GET", "/")
        h.call("viewer", "GET", "/")
        h.call("guest", "GET", "/")
        with services.factory.begin() as s:
            row = s.query(m.HaUser).filter_by(ha_user_id=HA_IDS["viewer"]).one()
            row.assigned_role = Role.VIEWER
        h.clients["anon"] = TestClient(app, client=PROXY, raise_server_exceptions=False)
        h.clients["direct"] = TestClient(
            app, client=("10.0.0.5", 1234), raise_server_exceptions=False
        )
    else:
        assert services.users is not None
        assert services.sessions is not None
        from app.api.routes.auth_routes import SetupBody  # noqa: F401

        users = services.users
        assert services.setup is not None
        token = services.setup.ensure() or ""
        users.create_first_admin(token, "alice", PASSWORD)
        admin_actor = Actor("user", "1", Role.ADMIN)
        users.create_user(admin_actor, "bob", Role.VIEWER)
        users.create_user(admin_actor, "carol", Role.GUEST)
        for who, name in (("admin", "alice"), ("viewer", "bob"), ("guest", "carol")):
            client = TestClient(
                app,
                base_url="https://localhost",
                headers={"Origin": "https://localhost"},
                client=("127.0.0.1", 5000),
                raise_server_exceptions=False,
            )
            h.clients[who] = client
            if who == "admin":
                password = PASSWORD
            else:
                with services.factory.begin() as s:
                    user = s.query(m.AppUser).filter_by(username=name).one()
                    user.password_hash = services.hasher.hash(PASSWORD)
                    user.must_change_password = False
                    user.initial_password_expires_at = None
                password = PASSWORD
            resp = client.post(
                "/login",
                json={"username": name, "password": password},
                headers={"X-CSRF-Token": services.csrf.issue("anonymous")},
            )
            assert resp.status_code == 200, resp.text
            sessions = services.sessions.list_for_user(_user_id(services, name))
            h.csrf_identity[who] = sessions[-1].public_id
        h.clients["anon"] = TestClient(
            app,
            base_url="https://localhost",
            headers={"Origin": "https://localhost"},
            client=("127.0.0.1", 5000),
            raise_server_exceptions=False,
        )
    return h


def _user_id(services: Services, name: str) -> int:
    with services.factory() as s:
        row = s.query(m.AppUser).filter_by(username=name).one()
        return row.id


@pytest.fixture(params=[Mode.INGRESS, Mode.STANDALONE], ids=["ingress", "standalone"])
def harness(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Harness]:
    h = build_harness(tmp_path / "data", request.param)
    yield h
    h.services.engine.dispose()


@pytest.fixture
def ingress(tmp_path: Path) -> Iterator[Harness]:
    h = build_harness(tmp_path / "data", Mode.INGRESS)
    yield h
    h.services.engine.dispose()


@pytest.fixture
def standalone(tmp_path: Path) -> Iterator[Harness]:
    h = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield h
    h.services.engine.dispose()


_ = (json, TlsMode)


@pytest.fixture(autouse=True)
def _reset_export_rate_limit() -> None:
    from app.api.routes import system

    system._last_export[0] = 0.0


@pytest.fixture(autouse=True)
def _reset_denial_log() -> None:
    """The log of denials writes a few lines per minute for the whole process."""
    from app.api.denials import DENIALS

    DENIALS._state.clear()


@pytest.fixture(autouse=True)
def _no_export_cooldown(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests export many times in a row; the pause has its own test."""
    from app.api.routes.common import EXPORT_GATE

    monkeypatch.setattr(EXPORT_GATE, "cooldown", 0.0)


@pytest.fixture(autouse=True)
def _restore_umask() -> Iterator[None]:
    """`prepare_data_dir` sets umask 077 for the life of the process (CON-I1); keep the other
    test modules independent of the tests that start the application."""
    import os

    previous = os.umask(0o022)
    os.umask(previous)
    yield
    os.umask(previous)
