"""SPEC 9 / criterion 2b: every route x {admin, viewer, guest, no identity} x both modes."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from fastapi.routing import APIRoute

from app.api.access import Access
from app.api.deps import ACCESS_ATTR
from app.api.errors import FORBIDDEN_BODY
from app.api.routes import load_all
from app.api.routing import ROUTES, RouteDef
from app.auth.modes import Mode
from app.core.types import ROLE_RANK
from tests.api.conftest import Harness, build_harness

load_all()

IDENTITIES = ("admin", "viewer", "guest", "anon")
FILL = {
    "month": "2025-01",
    "public_id": "0" * 32,
    "provider_id": "yahoo",
    "job_id": "abcdef0123456789",
    "scope_kind": "account",
    "ref": "999999",
}
# Closing the session of the identity under test would turn the next cases into "anonymous".
SKIP_AUTHENTICATED = {("POST", "/logout")}


def concrete(path: str) -> str:
    def fill(match: re.Match[str]) -> str:
        name, _, kind = match.group(1).partition(":")
        if kind == "int":
            return "999999"
        return FILL.get(name, "x")

    return re.sub(r"\{([^}]+)\}", fill, path)


@pytest.fixture(scope="module")
def harnesses(tmp_path_factory: pytest.TempPathFactory) -> Iterator[dict[Mode, Harness]]:
    out = {
        Mode.INGRESS: build_harness(tmp_path_factory.mktemp("matrix-ha"), Mode.INGRESS),
        Mode.STANDALONE: build_harness(tmp_path_factory.mktemp("matrix-sa"), Mode.STANDALONE),
    }
    yield out
    for h in out.values():
        h.services.engine.dispose()


def _cases() -> list[tuple[RouteDef, Mode, str]]:
    cases = []
    for definition in ROUTES:
        for mode in (Mode.INGRESS, Mode.STANDALONE):
            for who in IDENTITIES:
                cases.append((definition, mode, who))
    return cases


def _id(case: tuple[RouteDef, Mode, str]) -> str:
    d, mode, who = case
    return f"{mode.value}-{who}-{d.method}-{d.path}"


def allowed(access: Access, who: str) -> bool:
    if access.role is None:
        return True
    if who == "anon":
        return False
    role = {"admin": "admin", "viewer": "viewer", "guest": "guest"}[who]
    from app.core.types import Role

    return ROLE_RANK[Role(role)] >= ROLE_RANK[access.role]


@pytest.mark.parametrize("case", _cases(), ids=_id)
def test_route_levels(case: tuple[RouteDef, Mode, str], harnesses: dict[Mode, Harness]) -> None:
    definition, mode, who = case
    h = harnesses[mode]
    path = concrete(definition.path)
    if (definition.method, definition.path) in SKIP_AUTHENTICATED and who != "anon":
        pytest.skip("covered by its own test")
    headers = {"Accept": "application/json"}
    body = {} if definition.method != "GET" else None
    # A+C and A+R routes need the typed confirmation in Ingress; give it so the level is tested
    kwargs = {"json_body": {"confirmation": "confirmar"}} if body is not None else {}
    r = h.call(who, definition.method, path, headers=headers, **kwargs)

    if not definition.exists_in(mode):
        assert r.status_code == 404 or (who == "anon" and r.status_code in (401, 403, 404))
        return
    assert r.status_code < 500, (r.status_code, r.text)
    if who == "anon":
        if definition.path == "/healthz":
            assert r.status_code == 200
        elif mode is Mode.INGRESS:
            # no identity headers: refused by the gate, without a body
            assert r.status_code == 403
            assert r.content == b""
        elif definition.access.role is not None:
            assert r.status_code == 401
        return
    denied = r.status_code == 403 and r.content == FORBIDDEN_BODY
    if allowed(definition.access, who):
        assert not denied, (r.status_code, r.text)
        assert r.status_code != 401
    else:
        assert denied, (r.status_code, r.text)


def _api_routes(h: Harness) -> list[APIRoute]:
    found: list[APIRoute] = []
    for route in h.app.routes:
        inner = getattr(route, "original_router", None)
        for r in inner.routes if inner is not None else [route]:
            if isinstance(r, APIRoute):
                found.append(r)
    return found


def test_every_registered_route_declares_its_level(harnesses: dict[Mode, Harness]) -> None:
    for mode, h in harnesses.items():
        seen = 0
        for route in _api_routes(h):
            levels = [getattr(d.call, ACCESS_ATTR, None) for d in route.dependant.dependencies]
            assert any(isinstance(x, Access) for x in levels), (mode, route.path)
            seen += 1
        assert seen == len([d for d in ROUTES if d.exists_in(mode)])


def test_no_docs_or_openapi(harnesses: dict[Mode, Harness]) -> None:
    for mode, h in harnesses.items():
        for path in ("/docs", "/redoc", "/openapi.json"):
            assert h.call("admin", "GET", path).status_code == 404, (mode, path)


def test_ids_of_denied_routes_are_not_enumerable(harnesses: dict[Mode, Harness]) -> None:
    """The denial of a guest is identical for an existing and a missing id (WEB-I4)."""
    for h in harnesses.values():
        a = h.call("guest", "GET", "/accounts/1", headers={"Accept": "application/json"})
        b = h.call("guest", "GET", "/accounts/987654", headers={"Accept": "application/json"})
        assert a.status_code == b.status_code == 403
        assert a.content == b.content == FORBIDDEN_BODY
        assert {k for k in a.headers if k != "x-correlation-id"} == {
            k for k in b.headers if k != "x-correlation-id"
        }
