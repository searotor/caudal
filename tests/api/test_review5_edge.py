"""Regression tests of the phase 5 review: hostile inputs, repeated identity headers, errors."""

from __future__ import annotations

import pytest

from app.api.errors import FORBIDDEN_BODY, domain_error
from tests.api.conftest import Harness, ha_headers

JSON = {"Accept": "application/json"}


def test_non_ascii_digits_are_a_400_not_a_500(standalone: Harness) -> None:
    r = standalone.call("viewer", "GET", "/cashflow/\u00b2\u00b2\u00b2\u00b2-01", headers=JSON)
    assert r.status_code == 400
    assert r.json()["error"] == "E_MONTH_RANGE"


def test_csrf_token_with_non_ascii_digits_is_refused(standalone: Harness) -> None:
    csrf = standalone.services.csrf
    assert csrf.verify("anonymous", "\u00b2\u00b2.{}".format("a" * 64)) is False
    assert csrf.verify("anonymous", "\u0661\u0662\u0663.{}".format("a" * 64)) is False


def test_content_length_with_non_ascii_digits_is_not_a_500(standalone: Harness) -> None:
    client = standalone.clients["admin"]
    r = client.post(
        "/login",
        content=b"{}",
        headers={"Content-Length": b"\xb2", "Content-Type": "application/json", **JSON},
    )
    assert r.status_code < 500


def test_deeply_nested_json_is_a_400(standalone: Harness) -> None:
    body = ("[" * 200_000 + "]" * 200_000).encode()
    wrapped = b'{"a":' + body + b"}"
    r = standalone.clients["admin"].post(
        "/login",
        content=wrapped,
        headers={
            "Content-Type": "application/json",
            "X-CSRF-Token": standalone.token("anon"),
            **JSON,
        },
    )
    assert r.status_code == 400
    assert r.json()["error"] == "E_BODY_INVALID"


def test_static_path_with_a_nul_byte_is_a_404(standalone: Harness) -> None:
    r = standalone.clients["anon"].get("/static/css/app.css%00.png")
    assert r.status_code == 404
    r = standalone.clients["anon"].get("/static/%00")
    assert r.status_code == 404


def test_profile_upload_that_is_not_utf8_is_a_400(standalone: Harness) -> None:
    r = standalone.call(
        "admin",
        "POST",
        "/profiles/import",
        files={"file": ("p.yaml", b"id: \xff\xfe\xfd\n", "application/x-yaml")},
        headers=JSON,
    )
    assert r.status_code == 400
    assert r.json()["error"] == "E_PROFILE_ENCODING"


def test_operating_system_permission_error_is_a_500_not_a_403() -> None:
    os_error = domain_error(PermissionError(13, "Permission denied"))
    assert os_error is not None and os_error.status == 500
    domain = domain_error(PermissionError("E_FORBIDDEN"))
    assert domain is not None and domain.status == 403


def test_ha_users_limit_is_a_closed_error_not_a_500(ingress: Harness) -> None:
    from app.auth import ha

    original = ha.MAX_HA_USERS
    ha.MAX_HA_USERS = 1
    try:
        r = ingress.clients["anon"].get(
            "/", headers={**ha_headers("admin"), **JSON, "X-Remote-User-Id": "d" * 32}
        )
    finally:
        ha.MAX_HA_USERS = original
    assert r.status_code == 503
    assert r.json()["error"] == "E_HA_USERS_LIMIT"


@pytest.mark.parametrize(
    "name",
    ["X-Remote-User-Id", "X-Remote-User-Name", "X-Remote-User-Display-Name", "X-Ingress-Path"],
)
def test_repeated_identity_headers_are_refused(ingress: Harness, name: str) -> None:
    pairs = [(k.lower().encode(), v.encode()) for k, v in ha_headers("viewer").items()]
    pairs.append((name.lower().encode(), b"a" * 32 if name == "X-Remote-User-Id" else b"x"))
    from starlette.testclient import TestClient

    from tests.api.conftest import PROXY

    seen: list[int] = []

    async def probe(scope, receive, send):  # type: ignore[no-untyped-def]
        seen.append(1)

    # drive the ASGI app directly: the test client cannot send the same header twice
    import anyio

    sent: list[dict] = []  # type: ignore[type-arg]

    async def run() -> None:
        scope = {
            "type": "http",
            "method": "GET",
            "path": "/",
            "raw_path": b"/",
            "query_string": b"",
            "headers": [*pairs, (b"host", b"localhost")],
            "client": PROXY,
            "scheme": "http",
            "http_version": "1.1",
            "server": ("localhost", 80),
        }

        async def receive() -> dict:  # type: ignore[type-arg]
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message: dict) -> None:  # type: ignore[type-arg]
            sent.append(message)

        await ingress.app(scope, receive, send)

    anyio.run(run)
    _ = TestClient
    start = next(m for m in sent if m["type"] == "http.response.start")
    assert start["status"] == 403
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    assert body == b""
    assert FORBIDDEN_BODY  # the gate answers with no body at all


def test_csv_guard_looks_past_leading_whitespace_and_numbers_stay_numbers() -> None:
    from decimal import Decimal

    from app.api.routes.system import csv_safe

    assert csv_safe("  =1+1") == "'  =1+1"
    assert csv_safe(" \t@x") == "' \t@x"
    assert csv_safe("\u00a0-5") == "'\u00a0-5"
    for hidden in ("\uff1d1+1", "\u3164=1+1", "\u2800=1+1"):  # full-width, invisible fillers
        assert csv_safe(hidden) == "'" + hidden
    assert csv_safe("plain") == "plain"
    assert str(csv_safe(Decimal("1E+3"))) == "1000"


def test_export_csv_has_a_bom_and_quotes_every_text_cell(standalone: Harness) -> None:
    import io
    import zipfile

    from app.api.routes import system

    r = standalone.call("admin", "POST", "/institutions", json_body={"name": "=cmd"}, headers=JSON)
    assert r.status_code < 300, r.text
    system._last_export[0] = 0.0
    out = standalone.call("admin", "POST", "/export/data", json_body={"confirmation": "confirmar"})
    assert out.status_code == 200
    raw = zipfile.ZipFile(io.BytesIO(out.content)).read("institution.csv")
    assert raw.startswith(b"\xef\xbb\xbf")
    assert b'"\'=cmd"' in raw
    assert raw.splitlines()[0].startswith(b'\xef\xbb\xbf"id"')
