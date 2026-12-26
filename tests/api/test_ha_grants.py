"""Access given in advance and «Revoke access» for Home Assistant users (0.1.0.dev14). Invented
names and ids."""

from __future__ import annotations

from typing import Any

import pytest
from sqlalchemy import select

from app.auth.ha import HaRoleError
from app.core.types import Actor, Role
from app.db import models as m
from tests.api.conftest import Harness
from tests.api.test_ingress import JSON, audit_actions, level_body, pk_of

NEW_ID = "d" * 32
OTHER_ID = "f" * 32


def newcomer(h: Harness, ha_id: str, name: str, path: str = "/accounts") -> int:
    headers = {"X-Remote-User-Id": ha_id, "X-Remote-User-Name": name,
               "X-Remote-User-Display-Name": name.title(),
               "X-Ingress-Path": "/api/hassio_ingress/abcDEF123", **JSON}  # fmt: skip
    return int(h.clients["anon"].get(path, headers=headers).status_code)


def grant(h: Harness, user: str, who: str = "admin", **extra: Any) -> Any:
    body = {"user": user, "confirmation": "confirmar", **extra}
    return h.call(who, "POST", "/ha-users/grants", json_body=body, headers=JSON)


def grants(h: Harness) -> list[dict[str, Any]]:
    return list(h.call("admin", "GET", "/ha-users", headers=JSON).json()["grants"])


def test_an_id_given_in_advance_is_viewer_on_its_first_access(ingress: Harness) -> None:
    assert grant(ingress, NEW_ID.upper()).status_code == 200
    assert [g["ha_user_id"] for g in grants(ingress)] == [NEW_ID]
    assert newcomer(ingress, NEW_ID, "dora") == 200
    assert grants(ingress) == []  # used once
    with ingress.services.factory() as s:
        row = s.scalar(select(m.HaUser).where(m.HaUser.ha_user_id == NEW_ID))
        assert row is not None
        assert row.assigned_role is Role.VIEWER
    assert len(audit_actions(ingress, "role.grant_used")) == 1
    assert newcomer(ingress, NEW_ID, "dora", "/settings") == 403  # never an administrator


def test_a_username_goes_to_the_first_id_that_presents_it(ingress: Harness) -> None:
    assert grant(ingress, "  Dora ").status_code == 200
    assert [g["username"] for g in grants(ingress)] == ["dora"]
    assert newcomer(ingress, NEW_ID, "DORA") == 200
    assert newcomer(ingress, OTHER_ID, "dora") == 403


def test_what_cannot_be_given_in_advance(ingress: Harness) -> None:
    ingress.call("guest", "GET", "/")  # carol has opened Caudal
    for user, code in (("carol", "E_HA_USER_SEEN"), ("alice", "E_ADMIN_FIXED")):
        answer = grant(ingress, user)
        assert answer.status_code == 409
        assert answer.json()["error"] == code
    assert grant(ingress, "dora").status_code == 200
    assert grant(ingress, "Dora").json()["error"] == "E_HA_GRANT_EXISTS"
    assert grant(ingress, "eve", who="viewer").status_code == 403
    answer = ingress.call("admin", "POST", "/ha-users/grants", json_body={"user": "eve"},
                          headers=JSON)  # fmt: skip
    assert answer.json()["error"] == "E_CONFIRMATION_REQUIRED"
    assert grant(ingress, "eve", role="admin").status_code == 400  # no other level is accepted


def test_a_grant_can_be_cancelled_before_it_is_used(ingress: Harness) -> None:
    grant(ingress, NEW_ID)
    [g] = grants(ingress)
    answer = ingress.call("admin", "POST", f"/ha-users/grants/{g['id']}/delete", json_body={})
    assert answer.status_code == 200
    assert newcomer(ingress, NEW_ID, "dora") == 403


def test_revoking_takes_effect_on_the_next_request(ingress: Harness) -> None:
    ingress.call("guest", "GET", "/")
    carol, alice = pk_of(ingress, "guest"), pk_of(ingress, "admin")
    ingress.call("admin", "POST", f"/ha-users/{carol}/role", json_body=level_body("viewer"))
    assert ingress.call("guest", "GET", "/accounts", headers=JSON).status_code == 200
    page = ingress.call("admin", "GET", "/ha-users", headers={"Accept": "text/html"}).text
    assert f"/ha-users/{carol}/revoke" in page and "admins" in page
    body = {"confirmation": "confirmar"}
    answer = ingress.call("admin", "POST", f"/ha-users/{carol}/revoke", json_body=body)
    assert answer.status_code == 200
    assert ingress.call("guest", "GET", "/accounts", headers=JSON).status_code == 403
    for target, code in ((alice, "E_SELF_ROLE_CHANGE"),):
        answer = ingress.call("admin", "POST", f"/ha-users/{target}/revoke", json_body=body)
        assert answer.json()["error"] == code
    assert (
        ingress.call("admin", "POST", f"/ha-users/{carol}/revoke", json_body={}).status_code == 403
    )


def test_an_administrator_revoked_meanwhile_cannot_act(ingress: Harness) -> None:
    """Two administrators revoking each other at once: the writes go one after the other, and
    the second one is refused because its author is no longer an administrator."""
    ingress.call("guest", "GET", "/")
    ingress.call("viewer", "GET", "/")
    carol, bob = pk_of(ingress, "guest"), pk_of(ingress, "viewer")
    roles = ingress.services.ha_roles
    assert roles is not None
    alice_actor = Actor("ha", str(pk_of(ingress, "admin")), Role.ADMIN)
    roles.assign(carol, Role.ADMIN, alice_actor, "confirmar")
    roles.assign(bob, Role.ADMIN, alice_actor, "confirmar")
    stale_carol = Actor("ha", str(carol), Role.ADMIN)  # resolved before bob revoked her
    roles.revoke(carol, Actor("ha", str(bob), Role.ADMIN), "confirmar")
    with pytest.raises(HaRoleError) as refused:
        roles.revoke(bob, stale_carol, "confirmar")
    assert refused.value.code == "E_FORBIDDEN"


def test_a_name_too_long_once_normalized_is_refused(ingress: Harness) -> None:
    answer = grant(ingress, "\u00df" * 64)  # «ß» becomes «ss» when folded
    assert answer.status_code == 400
    assert answer.json()["error"] == "E_HA_GRANT_KEY"


def test_a_revoked_administrator_cannot_cancel_grants(ingress: Harness) -> None:
    ingress.call("guest", "GET", "/")
    carol = pk_of(ingress, "guest")
    roles = ingress.services.ha_roles
    assert roles is not None
    alice = Actor("ha", str(pk_of(ingress, "admin")), Role.ADMIN)
    roles.assign(carol, Role.ADMIN, alice, "confirmar")
    stale = Actor("ha", str(carol), Role.ADMIN)
    new = roles.grant(NEW_ID, alice, "confirmar")
    roles.revoke(carol, alice, "confirmar")
    with pytest.raises(HaRoleError) as refused:
        roles.delete_grant(new, stale)
    assert refused.value.code == "E_FORBIDDEN"
