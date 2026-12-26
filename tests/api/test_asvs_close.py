"""Closing the ASVS L2 pass: credential-change notices (2.2.3, 2.5.5), JSON as attachment
(14.4.2), rotation of ``secret.key`` (1.6.3) and the container CLI (2.5.3, 2.5.6)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app import cli
from app.auth.csrf import HmacCsrfTokens
from app.auth.passwords import Argon2PasswordHasher
from app.core.types import Actor, Role
from app.db import models as m
from tests.api.conftest import PASSWORD, Harness

JSON = {"Accept": "application/json"}
NEW = "another long passphrase 2026"


def _login(h: Harness, ip: str, name: str, password: str) -> tuple[TestClient, int]:
    client = TestClient(
        h.app,
        base_url="https://localhost",
        headers={"Origin": "https://localhost"},
        client=(ip, 7),
        raise_server_exceptions=False,
    )
    r = client.post(
        "/login",
        json={"username": name, "password": password},
        headers={"X-CSRF-Token": h.services.csrf.issue("anonymous"), **JSON},
    )
    return client, r.status_code


def _notices(client: TestClient) -> dict[str, object]:
    r = client.get("/", headers=JSON)
    assert r.status_code == 200, r.text
    assert "notices" in r.json(), r.text[:300]
    return dict(r.json()["notices"])


def test_password_change_is_announced_once_at_the_next_sign_in(standalone: Harness) -> None:
    users = standalone.services.users
    assert users is not None
    users.change_password(2, PASSWORD, NEW, None)  # bob
    # a stale session of bob is gone; the notice waits for the next sign-in
    client, status = _login(standalone, "10.9.0.1", "bob", NEW)
    assert status == 200
    first = _notices(client)["credential_changes"]
    assert isinstance(first, list) and [n["kind"] for n in first] == ["password_changed"]
    assert _notices(client)["credential_changes"] == []  # shown once
    client2, _ = _login(standalone, "10.9.0.2", "bob", NEW)
    assert _notices(client2)["credential_changes"] == []  # and not again at the next sign-in


def test_the_notice_is_not_shown_in_the_session_that_made_the_change(standalone: Harness) -> None:
    client = standalone.clients["viewer"]
    r = standalone.call(
        "viewer",
        "POST",
        "/me/password",
        json_body={"current": PASSWORD, "new": NEW},
        headers=JSON,
    )
    assert r.status_code == 200
    assert _notices(client)["credential_changes"] == []  # not the first page of this session
    again, _ = _login(standalone, "10.9.0.3", "bob", NEW)
    assert len(_notices(again)["credential_changes"]) == 1  # type: ignore[arg-type]


def test_reset_is_announced_after_the_forced_change_flow(standalone: Harness) -> None:
    users = standalone.services.users
    assert users is not None
    initial = users.reset_password(Actor("user", "1", Role.ADMIN), 3)  # carol
    client, status = _login(standalone, "10.9.0.4", "carol", initial)
    assert status == 200
    assert client.get("/", headers=JSON).status_code == 403  # the forced change comes first
    assert standalone.services.sessions is not None
    public_id = standalone.services.sessions.list_for_user(3)[-1].public_id
    users.change_password(3, initial, NEW, public_id)
    first = client.get("/", headers=JSON).json()  # carol is a guest: the closed guest home
    assert [n["kind"] for n in first["credential_changes"]] == ["password_reset"]
    assert "credential_changes" not in client.get("/", headers=JSON).json()  # shown once
    # (the forced change adds no second notice)
    with standalone.services.factory() as s:
        keys = [k for k in s.scalars(select(m.Setting.key)) if k.startswith("credential_notices.")]
    assert keys == []  # deleted once shown


def test_notices_are_per_user_and_hold_no_secret(standalone: Harness) -> None:
    users = standalone.services.users
    assert users is not None
    users.reset_password(Actor("user", "1", Role.ADMIN), 3)
    with standalone.services.factory() as s:
        rows = {r.key: r.value for r in s.scalars(select(m.Setting))}
    value = rows["credential_notices.3"]
    assert set(json.loads(value)[0]) == {"kind", "at"}
    assert "credential_notices.2" not in rows
    admin, _ = _login(standalone, "10.9.0.5", "alice", PASSWORD)
    assert _notices(admin)["credential_changes"] == []  # carol's notice is not alice's


def test_json_responses_are_attachments_and_pages_are_not(harness: Harness) -> None:
    r = harness.call("admin", "GET", "/", headers=JSON)
    assert r.headers["content-type"].startswith("application/json")
    assert r.headers["content-disposition"] == 'attachment; filename="api.json"'
    missing = harness.call("admin", "GET", "/no-such-route", headers=JSON)
    assert missing.status_code == 404
    assert "attachment" in missing.headers["content-disposition"]
    page = harness.call("admin", "GET", "/", headers={"Accept": "text/html"})
    assert page.headers["content-type"].startswith("text/html")
    assert "content-disposition" not in page.headers


def test_rotating_secret_key_invalidates_csrf_tokens_but_not_stored_sessions() -> None:
    old = HmacCsrfTokens(b"o" * 32)
    new = HmacCsrfTokens(b"n" * 32)  # secret.key deleted and recreated at restart
    token = old.issue("session-public-id")
    assert old.verify("session-public-id", token)
    assert not new.verify("session-public-id", token)


def test_restart_with_a_new_secret_key_keeps_sessions_and_needs_a_new_csrf_token(
    standalone: Harness, tmp_path: Path
) -> None:
    key = standalone.services.paths.secret_key
    old_token = standalone.token("admin")
    ok = standalone.call("admin", "POST", "/logout-never", json_body={}, headers=JSON)
    assert ok.status_code in (404, 405)  # the route does not exist; only to prove a call works
    key.write_bytes(b"\x07" * 32)  # rotation: replace the file, then restart
    services = standalone.services
    services.csrf = HmacCsrfTokens(key.read_bytes())
    stale = standalone.clients["admin"].post(
        "/me/sessions/none/revoke", json={}, headers={"X-CSRF-Token": old_token, **JSON}
    )
    assert stale.status_code == 403  # the old token no longer verifies
    page = standalone.clients["admin"].get("/", headers=JSON)
    assert page.status_code == 200  # the session itself lives in the database


# ----------------------------------------------------------------------------- CLI


def _data_dir(h: Harness) -> Path:
    return h.services.paths.root


def test_cli_reset_password_prints_a_random_password_audits_and_forces_a_change(
    standalone: Harness, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    env = {"CAUDAL_DATA_DIR": str(_data_dir(standalone))}
    # the CLI hashes with the default (slow) parameters: keep the test fast
    real = Argon2PasswordHasher

    def fast(pepper: bytes) -> Argon2PasswordHasher:
        assert len(pepper) == 32  # it was read from pepper.key
        # the harness application uses a fixed test pepper, not the file's
        return real(b"p" * 32, time_cost=1, memory_cost=8, parallelism=1)

    monkeypatch.setattr(cli, "Argon2PasswordHasher", fast)
    assert cli.main(["reset-password", "bob"], env) == 0
    out = capsys.readouterr()
    password = out.out.strip()
    assert len(password) >= 16 and " " not in password
    assert password not in out.err  # nothing but the password goes to stdout, logs to stderr
    users = standalone.services.users
    assert users is not None
    assert not users.verify_password(2, PASSWORD)  # the old password no longer works
    result = users.authenticate("bob", password, "10.9.1.1")
    assert result.must_change_password
    with standalone.services.factory() as s:
        row = s.scalar(select(m.AuditLog).where(m.AuditLog.action == "password.reset"))
        assert row is not None and row.actor_kind == "system"
        assert json.loads(row.detail or "{}") == {"via": "cli"}
    assert cli.main(["reset-password", "nobody-here"], env) == 1
    assert "E_USER_NOT_FOUND" in capsys.readouterr().err


def test_cli_without_a_data_directory_does_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["reset-password", "bob"], {"CAUDAL_DATA_DIR": str(tmp_path / "none")}) == 2
    assert not (tmp_path / "none").exists()
    assert capsys.readouterr().out == ""


def test_cli_revoke_sessions_closes_every_session(
    standalone: Harness, capsys: pytest.CaptureFixture[str]
) -> None:
    assert standalone.call("admin", "GET", "/", headers=JSON).status_code == 200
    assert cli.main(["revoke-sessions"], {"CAUDAL_DATA_DIR": str(_data_dir(standalone))}) == 0
    assert int(capsys.readouterr().out.strip()) >= 3
    assert standalone.call("admin", "GET", "/", headers=JSON).status_code == 401


# ----------------------------------------------------------------------------- show password


def test_show_password_control_is_own_csp_safe_script(standalone: Harness) -> None:
    js = standalone.call("anon", "GET", "/static/js/auth.js", headers={})
    assert js.status_code == 200
    text = js.text
    assert (
        'type = "checkbox"' in text and "aria-controls" in text and 'c.t("show_password")' in text
    )
    assert "innerHTML" not in text and "eval(" not in text  # no string-to-code, no markup
    page = standalone.call("anon", "GET", "/login", headers={"Accept": "text/html"})
    assert page.status_code == 200
    assert "/static/js/auth.js" in page.text and '"show_password"' in page.text
    assert "'unsafe-inline'" not in page.headers["content-security-policy"]


# ----------------------------------------------------------------------------- input validation


def _all_subclasses(cls: type) -> list[type]:
    found: list[type] = []
    for sub in cls.__subclasses__():
        found.append(sub)
        found.extend(_all_subclasses(sub))
    return found


def test_every_request_body_model_forbids_unknown_fields() -> None:
    import app.api.app  # noqa: F401 - imports every route module
    from app.api.body import Model

    models = _all_subclasses(Model)
    assert len(models) > 30
    for model in models:
        assert model.model_config.get("extra") == "forbid", model.__name__


def test_unknown_and_malformed_fields_are_refused_by_the_server(harness: Harness) -> None:
    good = harness.call("admin", "POST", "/institutions", json_body={"name": "Inv"}, headers=JSON)
    assert good.status_code in (200, 201), good.text
    extra = harness.call(
        "admin", "POST", "/institutions", json_body={"name": "Inv2", "x": 1}, headers=JSON
    )
    assert extra.status_code == 400
    wrong = harness.call("admin", "POST", "/institutions", json_body={"name": ["a"]}, headers=JSON)
    assert wrong.status_code == 400


# ----------------------------------------------------------------------------- never served


def test_files_in_data_are_never_served_by_the_static_route(standalone: Harness) -> None:
    tmp = standalone.services.paths.tmp
    (tmp / "upload.csv").write_text("a,b\n1,2\n")
    for path in (
        "/static/upload.csv",
        "/static/../tmp/upload.csv",
        "/static/%2e%2e/tmp/upload.csv",
        "/static/..%2ftmp%2fupload.csv",
        "/tm" + "p/upload.csv",
        "/static/js/../../../../../../data/secret.key",
    ):
        r = standalone.call("admin", "GET", path, headers={})
        assert r.status_code == 404, path
        assert b"a,b" not in r.content


# ----------------------------------------------------------------------------- no eval, no shell


def test_no_dynamic_code_or_shell_in_the_application_and_htmx_eval_is_off() -> None:
    import ast

    root = Path(__file__).resolve().parents[2] / "app"
    banned_calls = {"eval", "exec", "compile", "__import__"}
    banned_modules = {"subprocess", "pickle", "marshal", "shelve", "telnetlib"}
    for path in root.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Name):
                    assert fn.id not in banned_calls, (path, fn.id)
                if isinstance(fn, ast.Attribute) and isinstance(fn.value, ast.Name):
                    if path.name == "cli.py" and fn.attr == "execv":
                        continue  # the single re-exec through drop.sh (F6-M1), fixed path
                    assert (fn.value.id, fn.attr) not in {
                        ("os", "system"),
                        ("os", "popen"),
                        ("os", "execv"),
                        ("os", "spawnl"),
                    }, (path, fn.attr)
                for kw in node.keywords:
                    assert not (kw.arg == "shell" and getattr(kw.value, "value", False)), path
            if isinstance(node, ast.Import):
                assert not {a.name.split(".")[0] for a in node.names} & banned_modules, path
            if isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in banned_modules, path
    templates = root / "web" / "templates"
    for name in ("base.html", "auth_base.html"):
        assert '"allowEval":false' in (templates / name).read_text(encoding="utf8"), name
    for js in (root / "web" / "static" / "js").glob("*.js"):
        text = js.read_text(encoding="utf8")
        assert "eval(" not in text and "new Function" not in text, js.name


def test_a_failing_migration_ends_startup_with_a_closed_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.__main__ as entry
    from app.db import engine as db_engine

    def boom(_cfg: object, _rev: str) -> None:
        raise RuntimeError("secret detail")

    monkeypatch.setattr(db_engine.command, "upgrade", boom)
    monkeypatch.setenv("CAUDAL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("SUPERVISOR_TOKEN", raising=False)
    monkeypatch.delenv("CAUDAL_TLS", raising=False)
    assert entry.main() == 1
