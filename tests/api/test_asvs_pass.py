"""ASVS pass: denial log, startup purge, uvicorn arguments, minimum TLS, and the checks of
behaviour that already existed (initial password expiry, repeated parameters, content types,
charset, CORS, session purge and audit retention)."""

from __future__ import annotations

import logging
import ssl
import tempfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app.api.app import create_app
from app.api.config import AppConfig
from app.api.denials import LIMIT, WINDOW, DenialLog
from app.auth.modes import Mode, TlsMode
from app.auth.tls import enforce_min_tls_version, prepare_tls, uvicorn_tls_kwargs
from app.auth.users import AuthError
from app.core.types import Actor, Role
from app.db import models as m
from tests.api.conftest import Harness, build_harness, fast_hasher

JSON = {"Accept": "application/json"}
HTML = {"Accept": "text/html"}


# ----------------------------------------------------------------------------- 7.1.3 / 7.2.2


def _denials(caplog: pytest.LogCaptureFixture) -> list[dict[str, Any]]:
    return [
        r.caudal_fields  # type: ignore[attr-defined]
        for r in caplog.records
        if r.getMessage() == "ACCESS_DENIED"
    ]


def test_denials_are_logged_by_reason_without_identity_or_path(
    harness: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    harness.call("guest", "GET", "/accounts", headers=JSON)  # level
    harness.call("admin", "POST", "/holders", json_body={"display_name": "X"}, csrf=False)  # csrf
    harness.call("direct", "GET", "/", headers=JSON) if "direct" in harness.clients else None
    fields = _denials(caplog)
    reasons = [f["reason"] for f in fields]
    assert "level" in reasons and "csrf" in reasons
    if harness.mode is Mode.INGRESS:
        assert "gate" in reasons
    text = " ".join(r.getMessage() + str(getattr(r, "caudal_fields", "")) for r in caplog.records)
    for secret in ("/accounts", "/holders", "carol", "alice", "10.0.0.5", "127.0.0.1"):
        assert secret not in text


def test_denials_are_rate_limited_with_a_summary_line(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    clock = [0.0]
    log = DenialLog(lambda: clock[0])
    for _ in range(LIMIT + 25):
        log.note("csrf")
    assert len(_denials(caplog)) == LIMIT
    clock[0] += WINDOW + 1
    log.note("csrf")  # the new window: one summary of the 25 suppressed, then the line itself
    summary = [r for r in caplog.records if r.getMessage() == "ACCESS_DENIED_SUPPRESSED"]
    assert len(summary) == 1 and summary[0].caudal_fields["count"] == 25  # type: ignore[attr-defined]
    assert len(_denials(caplog)) == LIMIT + 1
    log.note("level")  # another reason has its own budget
    assert _denials(caplog)[-1]["reason"] == "level"


# ----------------------------------------------------------------------------- 8.1.2


def test_leftover_temporary_files_are_purged_at_startup(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "data", Mode.STANDALONE)
    tmp_dir = h.services.paths.tmp
    leftover = tmp_dir / "crashed-upload"
    leftover.write_bytes(b"x")
    with TestClient(h.app):  # runs the lifespan
        assert not leftover.exists()
    h.services.engine.dispose()


# ----------------------------------------------------------------------------- 14.1.3 / 14.3.3


def test_uvicorn_runs_without_proxy_headers_or_server_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.__main__ as entry

    captured: dict[str, Any] = {}
    monkeypatch.setattr(entry, "_serve", lambda app, root, **kw: captured.update(kw))
    monkeypatch.setattr(tempfile, "tempdir", tempfile.tempdir)  # main() changes it
    monkeypatch.setenv("CAUDAL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.delenv("CAUDAL_TLS", raising=False)
    assert entry.main() == 0
    assert captured["proxy_headers"] is False
    assert captured["forwarded_allow_ips"] == ""
    assert captured["server_header"] is False
    assert captured["access_log"] is False
    assert captured["ssl_certfile"] is None


# ----------------------------------------------------------------------------- 9.1.3


def test_tls_contexts_refuse_anything_older_than_1_2(tmp_path: Path) -> None:
    import uvicorn.config as uvicorn_config

    files = prepare_tls(tmp_path, TlsMode.SELF_SIGNED, ("localhost",))
    assert files is not None
    enforce_min_tls_version()
    enforce_min_tls_version()  # idempotent
    kwargs = uvicorn_tls_kwargs(files)
    ctx = uvicorn_config.create_ssl_context(
        kwargs["ssl_certfile"],
        kwargs["ssl_keyfile"],
        None,
        ssl.PROTOCOL_TLS_SERVER,
        ssl.CERT_NONE,
        None,
        kwargs["ssl_ciphers"],
    )
    assert ctx.minimum_version >= ssl.TLSVersion.TLSv1_2


# ----------------------------------------------------------------------------- 2.3.1


def test_initial_password_expires_after_72_hours(standalone: Harness) -> None:
    users = standalone.services.users
    assert users is not None
    admin = Actor("user", "1", Role.ADMIN)
    _uid, initial = users.create_user(admin, "dave", Role.VIEWER)
    now = datetime.now(UTC)
    users._clock = lambda: now + timedelta(hours=71)  # type: ignore[method-assign]
    assert users.authenticate("dave", initial, "10.50.0.1").must_change_password
    users._clock = lambda: now + timedelta(hours=73)  # type: ignore[method-assign]
    with pytest.raises(AuthError) as err:
        users.authenticate("dave", initial, "10.50.0.2")
    assert err.value.code == "E_LOGIN"


# ----------------------------------------------------------------------------- 5.1.1


def test_repeated_query_and_body_parameters_are_refused(harness: Harness) -> None:
    r = harness.call("viewer", "GET", "/movements?page=1&page=2", headers=JSON)
    assert r.status_code == 400
    r = harness.call(
        "admin",
        "POST",
        "/holders",
        data="display_name=A&display_name=B",
        headers={**JSON, "Content-Type": "application/x-www-form-urlencoded"},
    )
    assert r.status_code == 400


# ----------------------------------------------------------------------------- 13.1.5 / 13.2.5


def test_an_unexpected_content_type_is_a_415(harness: Harness) -> None:
    r = harness.call(
        "admin", "POST", "/holders", data="x", headers={**JSON, "Content-Type": "text/plain"}
    )
    assert r.status_code == 415
    r = harness.call(
        "admin", "POST", "/holders", data="<a/>", headers={**JSON, "Content-Type": "text/xml"}
    )
    assert r.status_code == 415


# ----------------------------------------------------------------------------- 14.4.1


def test_text_responses_declare_utf8(harness: Harness) -> None:
    page = harness.call("viewer", "GET", "/holders/999999", headers=HTML)  # the error page
    assert page.headers["content-type"].lower() == "text/html; charset=utf-8"
    home = harness.call("viewer", "GET", "/", headers=HTML)
    assert home.headers["content-type"].lower() == "text/html; charset=utf-8"
    data = harness.call("viewer", "GET", "/holders", headers=JSON)
    assert data.headers["content-type"].split(";")[0] == "application/json"


# ----------------------------------------------------------------------------- 14.5.3


def test_no_cors_headers_even_with_an_origin(harness: Harness) -> None:
    origin = {"Origin": "https://evil.example"}
    r = harness.call("viewer", "GET", "/holders", headers={**JSON, **origin})
    assert not [h for h in r.headers if h.lower().startswith("access-control-")]
    pre = harness.call(
        "viewer",
        "OPTIONS",
        "/holders",
        headers={**origin, "Access-Control-Request-Method": "POST"},
        csrf=False,
    )
    assert not [h for h in pre.headers if h.lower().startswith("access-control-")]
    assert pre.status_code != 200 or not pre.headers.get("allow", "").startswith("POST")


# ----------------------------------------------------------------------------- 8.3.8


def test_expired_sessions_are_purged_and_old_audit_rows_are_dropped(standalone: Harness) -> None:
    sessions = standalone.services.sessions
    assert sessions is not None
    before = len(standalone.services.factory().scalars(select(m.UserSession)).all())
    assert before >= 1
    real_now = sessions._clock
    sessions._clock = lambda: real_now() + timedelta(days=2)  # type: ignore[method-assign]
    assert sessions.purge_expired() == before
    old = (datetime.now(UTC) - timedelta(days=800)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    recent = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
    with standalone.services.factory.begin() as s:
        for at in (old, recent):
            s.add(
                m.AuditLog(
                    at=at,
                    actor_kind=m.ActorKind.SYSTEM,
                    action="test.row",
                    outcome=m.AuditOutcome.OK,
                )
            )
    standalone.services.maintenance._housekeeping()
    with standalone.services.factory() as s:
        ats = [r.at for r in s.scalars(select(m.AuditLog).where(m.AuditLog.action == "test.row"))]
    assert ats == [recent]


def test_app_factory_accepts_the_tmp_purge_without_a_data_dir_race(tmp_path: Path) -> None:
    config = AppConfig(mode=Mode.STANDALONE, data_dir=tmp_path / "d")
    app = create_app(config, hasher=fast_hasher())
    with TestClient(app):
        pass
    app.state.services.engine.dispose()
