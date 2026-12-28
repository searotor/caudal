"""Criteria 2 and 2b: the Ingress proxy gate and the levels of Home Assistant users."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import select
from starlette.testclient import TestClient

from app.api.app import create_app
from app.api.config import AppConfig
from app.api.errors import FORBIDDEN_BODY
from app.api.routing import ROUTES
from app.auth.modes import AddonOptions, Mode
from app.core.types import Role
from app.db import models as m
from tests.api.conftest import (
    HA_IDS,
    PROXY,
    Harness,
    build_harness,
    fast_hasher,
    ha_headers,
)
from tests.api.test_matrix import concrete

JSON = {"Accept": "application/json"}
ROOT = Path(__file__).resolve().parents[2]


def audit_actions(h: Harness, action: str) -> list[m.AuditLog]:
    with h.services.factory() as s:
        return list(s.scalars(select(m.AuditLog).where(m.AuditLog.action == action)))


# ----------------------------------------------------------------------------- criterion 2


@pytest.mark.parametrize("peer", ["10.0.0.5", "172.30.32.3", "127.0.0.1", "172.30.32.20"])
def test_direct_access_is_refused_even_with_forged_headers(ingress: Harness, peer: str) -> None:
    client = TestClient(ingress.app, client=(peer, 9999), raise_server_exceptions=False)
    forged = {
        **ha_headers("admin"),
        "X-Forwarded-For": "172.30.32.2",
        "X-Real-IP": "172.30.32.2",
        "Forwarded": "for=172.30.32.2",
    }
    for d in ROUTES:
        if not d.exists_in(Mode.INGRESS) or d.path == "/healthz":
            continue
        r = client.request(
            d.method, concrete(d.path), headers=forged, json={} if d.method != "GET" else None
        )
        assert r.status_code == 403, (peer, d.path)
        assert r.content == b""


def test_proxy_without_user_id_or_with_a_bad_one_is_refused(ingress: Harness) -> None:
    client = ingress.clients["anon"]
    assert client.get("/").status_code == 403
    for bad in ("", "A" * 32, "a" * 31, "g" * 32, "a" * 33):
        r = client.get("/", headers={"X-Remote-User-Id": bad})
        assert r.status_code == 403, bad


def test_healthz_only_from_the_proxy_or_loopback(ingress: Harness) -> None:
    assert ingress.clients["anon"].get("/healthz").text == "ok"
    local = TestClient(ingress.app, client=("127.0.0.1", 1), raise_server_exceptions=False)
    assert local.get("/healthz").status_code == 200
    assert ingress.clients["direct"].get("/healthz").status_code == 403


def test_ingress_path_is_validated(ingress: Harness) -> None:
    ok = ingress.call("admin", "GET", "/", headers={"Accept": "text/html"})
    assert ok.status_code == 200
    bad = ingress.call(
        "admin", "GET", "/", headers={"Accept": "text/html", "X-Ingress-Path": '/evil"><script>'}
    )
    assert bad.status_code == 200
    assert "evil" not in bad.text


def test_ingress_sets_no_cookies(ingress: Harness) -> None:
    for who in HA_IDS:
        r = ingress.call(who, "GET", "/")
        assert "set-cookie" not in r.headers


def test_no_claim_route_and_homeassistant_api_is_off() -> None:
    assert not [d for d in ROUTES if "claim" in d.path or "reclam" in d.path]
    config = yaml.safe_load((ROOT / "addon" / "config.yaml").read_text("utf-8"))
    assert config["homeassistant_api"] is False
    assert config["panel_admin"] is False


# ----------------------------------------------------------------------------- criterion 2b


def test_new_user_is_guest_and_sees_only_the_home(ingress: Harness) -> None:
    newcomer = "d" * 32
    client = ingress.clients["guest"]
    headers = {"X-Remote-User-Id": newcomer, "X-Remote-User-Name": "dave", **JSON}
    assert client.get("/", headers=headers).status_code == 200
    with ingress.services.factory() as s:
        row = s.scalar(select(m.HaUser).where(m.HaUser.ha_user_id == newcomer))
        assert row is not None
        assert row.assigned_role is Role.GUEST
    for path in ("/accounts", "/movements", "/cashflow", "/categories", "/import", "/audit"):
        r = client.get(path, headers=headers)
        assert r.status_code == 403
        assert r.content == FORBIDDEN_BODY
    # a hand-typed Ingress URL and a fragment or JSON: the same answer
    for extra in ({"HX-Request": "true"}, {"Accept": "application/json"}, {}):
        r = client.get("/accounts", headers={**headers, **extra})
        assert r.content == FORBIDDEN_BODY


def test_viewer_cannot_post_anything(ingress: Harness) -> None:
    # SPEC 9: the loan previews and the simulations of a portfolio write nothing and are open to `viewer`;
    # nothing else is.
    # `writes=False` only says that no figure changes: the level is checked all the same
    previews = [
        "/loans/preview",
        "/loans/{id:int}/events/preview",
        "/loans/{id:int}/rates/preview",
        "/portfolios/reports/sale",
        "/portfolios/{id:int}/buy",
    ]
    assert sorted(d.path for d in ROUTES if not d.writes and d.access.role is Role.VIEWER) == (
        previews
    )
    assert sorted({d.path for d in ROUTES if not d.writes} - set(previews)) == [
        "/backup/create",
        "/backup/restore/cancel",
        "/backup/restore/check",
        "/backup/restore/chunk",
        "/backup/restore/confirm",
        "/backup/restore/start",
        "/backup/restore/upload",
        "/categories/rules/apply/preview",
        "/export/data",
        "/export/profiles",
        "/ha-users/grants",
        "/ha-users/grants/{id:int}/delete",
        "/ha-users/{id:int}/revoke",
        "/ha-users/{id:int}/role",
        "/login",
        "/logout",
        "/me/password",
        "/me/sessions/{public_id}/revoke",
        "/movements/review/{id:int}/rule",
        "/notices/{id:int}/dismiss",
        "/profiles/catalog/check",
        "/profiles/catalog/clear",
        "/profiles/test",
        "/profiles/{id:int}/community",
        "/profiles/{id:int}/export",
        "/reauth",
        "/users",
        "/users/{id:int}",
        "/users/{id:int}/disable",
        "/users/{id:int}/reset",
        "/users/{id:int}/sessions/revoke",
    ]
    for d in ROUTES:
        if d.path in previews:
            continue
        if d.method == "GET" or not d.exists_in(Mode.INGRESS) or d.access.role is None:
            continue
        r = ingress.call("viewer", d.method, concrete(d.path), json_body={}, headers=JSON)
        if d.access.role is Role.GUEST:
            continue
        assert r.status_code == 403 and r.content == FORBIDDEN_BODY, d.path


def test_admin_names_bind_to_the_first_id_and_a_second_id_is_refused(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "d", Mode.INGRESS)
    impostor = {
        "X-Remote-User-Id": "e" * 32,
        "X-Remote-User-Name": "alice",
        "X-Remote-User-Display-Name": "Alice",
        **JSON,
    }
    client = h.clients["guest"]
    r = client.get("/", headers=impostor)
    assert r.status_code == 200
    assert r.json()["message"].startswith("No tienes permisos")  # a guest, not an admin
    assert client.get("/audit", headers=impostor).status_code == 403
    assert len(audit_actions(h, "role.admin_name_conflict")) == 1
    client.get("/", headers=impostor)  # reported once per user, not on every request
    assert len(audit_actions(h, "role.admin_name_conflict")) == 1
    with h.services.factory() as s:
        bound = s.scalar(select(m.HaUser).where(m.HaUser.bound_admin_name == "alice"))
        assert bound is not None
        assert bound.ha_user_id == HA_IDS["admin"]
    assert h.call("admin", "GET", "/audit", headers=JSON).status_code == 200
    users = h.call("admin", "GET", "/ha-users", headers=JSON).json()["users"]
    assert any(u["name_conflict"] for u in users)
    h.services.engine.dispose()


def make_ingress(tmp_path: Path, admins: tuple[str, ...]) -> Harness:
    config = AppConfig(
        mode=Mode.INGRESS, data_dir=tmp_path, addon_options=AddonOptions(admins=admins)
    )
    app = create_app(config, hasher=fast_hasher())
    h = Harness(Mode.INGRESS, app, app.state.services)
    for who in HA_IDS:
        h.clients[who] = TestClient(app, client=PROXY, raise_server_exceptions=False)
        h.csrf_identity[who] = HA_IDS[who]
    return h


def test_empty_option_blocks_everyone_even_assigned_roles(tmp_path: Path) -> None:
    h = make_ingress(tmp_path / "d", ())
    for who in HA_IDS:
        h.call(who, "GET", "/")
    with h.services.factory.begin() as s:
        for row in s.scalars(select(m.HaUser)):
            row.assigned_role = Role.ADMIN if row.ha_user_id == HA_IDS["admin"] else Role.VIEWER
    for who in HA_IDS:
        r = h.call(who, "GET", "/", headers=JSON)
        assert r.status_code == 200
        assert "administradores" in r.json()["message"]
        assert h.call(who, "GET", "/accounts", headers=JSON).status_code == 403
    h.services.engine.dispose()


def test_option_name_that_never_entered_leaves_no_admin(tmp_path: Path) -> None:
    h = make_ingress(tmp_path / "d", ("zoe",))
    r = h.call("guest", "GET", "/", headers=JSON)
    assert "administradores" in r.json()["message"]
    h.services.engine.dispose()


def level_body(role: str) -> dict[str, Any]:
    return {"role": role, "confirmation": "confirmar"}


def pk_of(h: Harness, who: str) -> int:
    with h.services.factory() as s:
        row = s.scalar(select(m.HaUser).where(m.HaUser.ha_user_id == HA_IDS[who]))
        assert row is not None
        return row.id


def test_admin_promotes_a_user_who_can_then_assign_levels(ingress: Harness) -> None:
    ingress.call("guest", "GET", "/")
    carol = pk_of(ingress, "guest")
    r = ingress.call("admin", "POST", f"/ha-users/{carol}/role", json_body=level_body("admin"))
    assert r.status_code == 200, r.text
    assert ingress.call("guest", "GET", "/audit", headers=JSON).status_code == 200
    bob = pk_of(ingress, "viewer")
    r2 = ingress.call("guest", "POST", f"/ha-users/{bob}/role", json_body=level_body("guest"))
    assert r2.status_code == 200
    assert ingress.call("viewer", "GET", "/accounts", headers=JSON).status_code == 403
    rows = audit_actions(ingress, "role.change")
    assert len(rows) == 2
    detail = json.loads(rows[0].detail or "{}")
    assert detail == {"from": "guest", "to": "admin"}
    assert rows[0].object_id == carol
    assert "carol" not in (rows[0].detail or "").lower()


def test_level_change_rules(ingress: Harness) -> None:
    alice, bob = pk_of(ingress, "admin"), pk_of(ingress, "viewer")
    # nobody changes their own level; option admins cannot be demoted
    r = ingress.call("admin", "POST", f"/ha-users/{alice}/role", json_body=level_body("viewer"))
    assert r.status_code == 409 and r.json()["error"] == "E_SELF_ROLE_CHANGE"
    ingress.call("viewer", "GET", "/")
    ingress.call("admin", "POST", f"/ha-users/{bob}/role", json_body=level_body("admin"))
    r = ingress.call("viewer", "POST", f"/ha-users/{alice}/role", json_body=level_body("guest"))
    assert r.status_code == 409 and r.json()["error"] == "E_ADMIN_FIXED"
    # unknown user
    r = ingress.call("admin", "POST", "/ha-users/99999/role", json_body=level_body("guest"))
    assert r.status_code == 404


def test_typed_confirmation_is_required_in_ingress(ingress: Harness) -> None:
    carol = pk_of(ingress, "guest")
    for body in ({"role": "viewer"}, {"role": "viewer", "confirmation": "ok"}):
        r = ingress.call("admin", "POST", f"/ha-users/{carol}/role", json_body=body)
        assert r.status_code == 403 and r.json()["error"] == "E_CONFIRMATION_REQUIRED"
    r = ingress.call("admin", "POST", "/export/data", json_body={})
    assert r.status_code == 403 and r.json()["error"] == "E_CONFIRMATION_REQUIRED"
    r = ingress.call("admin", "POST", "/settings/wipe", json_body={})
    assert r.status_code == 403 and r.json()["error"] == "E_CONFIRMATION_REQUIRED"
    assert (
        ingress.call(
            "admin", "POST", "/export/data", json_body={"confirmation": "CONFIRM"}
        ).status_code
        == 200
    )


def test_the_last_admin_check_refuses_a_change_that_would_leave_none(tmp_path: Path) -> None:
    """The guard runs inside the same transaction: with the option emptied by the HA admin and
    the only assigned admin demoted by itself... it cannot be reached through the API, so the
    service is exercised directly with an admin that no longer exists as such."""
    from app.auth.ha import HaRoleError
    from app.core.types import Actor

    h = make_ingress(tmp_path / "d", ("alice",))
    h.call("viewer", "GET", "/")
    pk = pk_of(h, "viewer")
    ghost = Actor("ha", "99999", Role.ADMIN)  # an admin that is not in the table
    with h.services.factory.begin() as s:
        s.add(
            m.HaUser(
                ha_user_id="9" * 32, assigned_role=Role.GUEST, first_seen_at="x", last_seen_at="x"
            )
        )
    roles = h.services.ha_roles
    assert roles is not None
    # an author that is no longer an administrator is refused first (0.1.0.dev14)
    with pytest.raises(HaRoleError) as err:
        roles.assign(pk, Role.VIEWER, ghost, "confirmar")
    assert err.value.code == "E_FORBIDDEN"
    # nobody is an admin yet (alice never entered): assigning viewer must not pass silently
    with pytest.raises(HaRoleError) as err:
        roles.assign(pk, Role.VIEWER, Actor("system", None, Role.ADMIN), "confirmar")
    assert err.value.code == "E_LAST_ADMIN"
    h.services.engine.dispose()


def test_names_are_never_in_audit_or_logs(
    ingress: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    carol = pk_of(ingress, "guest")
    ingress.call("admin", "POST", f"/ha-users/{carol}/role", json_body=level_body("viewer"))
    with ingress.services.factory() as s:
        rows = [f"{r.actor_id}{r.detail}{r.object_type}" for r in s.scalars(select(m.AuditLog))]
    blob = " ".join(rows).lower() + caplog.text.lower()
    for name in ("alice", "bob", "carol"):
        assert name not in blob


def test_ha_users_page_lists_levels_and_sources(ingress: Harness) -> None:
    data = ingress.call("admin", "GET", "/ha-users", headers=JSON).json()
    by_name = {u["username"]: u for u in data["users"]}
    assert by_name["alice"]["source"] == "option"
    assert by_name["alice"]["effective_role"] == "admin"
    assert by_name["bob"]["source"] == "assigned"
    assert by_name["carol"]["source"] == "default"
    assert data["notice"] == "never_opened_users_do_not_appear"


def test_standalone_only_routes_do_not_exist_in_ingress(ingress: Harness) -> None:
    for path in ("/login", "/setup", "/users", "/me/sessions", "/reauth", "/me/password"):
        assert ingress.call("admin", "GET", path, headers=JSON).status_code == 404, path
