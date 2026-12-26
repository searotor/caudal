"""Headers (criterion 4), CSRF (4b), size limits and generic errors, on every route."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.api.errors import FORBIDDEN_BODY
from app.api.routes import load_all
from app.api.routing import ROUTES
from app.auth.modes import Mode
from tests.api.conftest import Harness, build_harness
from tests.api.test_matrix import concrete

load_all()
JSON = {"Accept": "application/json"}
COMMON = {
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cross-origin-resource-policy": "same-origin",
    "x-xss-protection": "0",
    "permissions-policy": (
        "accelerometer=(), camera=(), display-capture=(), geolocation=(), gyroscope=(), hid=(), "
        "magnetometer=(), microphone=(), midi=(), payment=(), serial=(), usb=(), "
        "xr-spatial-tracking=()"
    ),
    "cache-control": "no-store",
    "pragma": "no-cache",
}
CSP_INGRESS = (
    "default-src 'none'; script-src 'nonce-{n}'; style-src 'nonce-{n}'; img-src 'self'; "
    "font-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'self'; "
    "frame-src 'none'; worker-src 'none'; manifest-src 'none'; object-src 'none'; base-uri 'none'"
)
CSP_STANDALONE = CSP_INGRESS.replace("frame-ancestors 'self'", "frame-ancestors 'none'").replace(
    "manifest-src 'none'", "manifest-src 'self'"
)


def check_headers(h: Harness, headers: dict[str, str]) -> None:
    for name, value in COMMON.items():
        assert headers.get(name) == value, name
    assert "server" not in headers
    assert "x-powered-by" not in headers
    csp = headers["content-security-policy"]
    nonce = re.search(r"script-src 'nonce-([A-Za-z0-9_-]{16,})'", csp)
    assert nonce is not None
    assert "unsafe-inline" not in csp
    assert "unsafe-eval" not in csp
    if h.mode is Mode.INGRESS:
        assert csp == CSP_INGRESS.format(n=nonce.group(1))
        assert headers["x-frame-options"] == "SAMEORIGIN"
        for forbidden in (
            "strict-transport-security",
            "clear-site-data",
            "cross-origin-opener-policy",
        ):
            assert forbidden not in headers
    else:
        assert csp == CSP_STANDALONE.format(n=nonce.group(1))  # tls off: no upgrade directive
        assert headers["x-frame-options"] == "DENY"
        assert headers["cross-origin-opener-policy"] == "same-origin"
        assert "strict-transport-security" not in headers


def test_headers_on_every_get_route_and_identity(harness: Harness) -> None:
    for d in ROUTES:
        if d.method != "GET" or not d.exists_in(harness.mode):
            continue
        for who in ("admin", "viewer", "guest", "anon"):
            r = harness.call(who, "GET", concrete(d.path), headers=JSON)
            check_headers(harness, {k.lower(): v for k, v in r.headers.items()})


def test_headers_on_gate_and_error_responses(ingress: Harness) -> None:
    direct = ingress.call("direct", "GET", "/", headers=ha_forged())
    assert direct.status_code == 403
    check_headers(ingress, dict(direct.headers))
    missing = ingress.call("admin", "GET", "/nope")
    assert missing.status_code == 404
    check_headers(ingress, dict(missing.headers))


def ha_forged() -> dict[str, str]:
    return {
        "X-Remote-User-Id": "a" * 32,
        "X-Forwarded-For": "172.30.32.2",
        "X-Remote-User-Name": "alice",
    }


def test_every_unsafe_route_needs_a_valid_csrf_token(harness: Harness) -> None:
    other = "f" * 32
    for d in ROUTES:
        if d.method == "GET" or not d.exists_in(harness.mode) or d.access.role is None:
            continue
        path = concrete(d.path)
        no_token = harness.call("admin", d.method, path, json_body={}, csrf=False, headers=JSON)
        assert no_token.status_code == 403, (d.path, no_token.status_code)
        assert no_token.content == FORBIDDEN_BODY, d.path
        bad = harness.call(
            "admin", d.method, path, json_body={}, csrf=False,
            headers={**JSON, "X-CSRF-Token": harness.services.csrf.issue(other)},
        )  # fmt: skip
        assert bad.content == FORBIDDEN_BODY, d.path
        forged = harness.call(
            "admin",
            d.method,
            path,
            json_body={},
            csrf=False,
            headers={**JSON, "X-CSRF-Token": "1.x"},
        )
        assert forged.content == FORBIDDEN_BODY, d.path


def test_csrf_token_of_another_user_is_not_valid(harness: Harness) -> None:
    token = harness.services.csrf.issue(harness.csrf_identity["viewer"])
    r = harness.call(
        "admin", "POST", "/institutions", json_body={"name": "X"}, csrf=False,
        headers={"X-CSRF-Token": token},
    )  # fmt: skip
    assert r.status_code == 403


def test_expired_csrf_token(harness: Harness) -> None:
    from app.auth.csrf import HmacCsrfTokens

    old = HmacCsrfTokens(b"s" * 32, clock=lambda: 0.0)
    token = old.issue("x")
    assert not HmacCsrfTokens(b"s" * 32, clock=lambda: 13 * 3600.0).verify("x", token)
    assert HmacCsrfTokens(b"s" * 32, clock=lambda: 11 * 3600.0).verify("x", token)


def test_cross_site_post_is_refused_even_with_a_token(harness: Harness) -> None:
    for site in ("cross-site", "same-site", "none"):
        r = harness.call(
            "admin", "POST", "/institutions", json_body={"name": "Y"},
            headers={"Sec-Fetch-Site": site},
        )  # fmt: skip
        assert r.status_code == 403, site
    ok = harness.call(
        "admin", "POST", "/institutions", json_body={"name": "Y"},
        headers={"Sec-Fetch-Site": "same-origin"},
    )  # fmt: skip
    assert ok.status_code == 201


def test_form_field_token_is_accepted(harness: Harness) -> None:
    token = harness.token("admin")
    r = harness.call(
        "admin", "POST", "/institutions", data={"name": "Form", "csrf_token": token}, csrf=False
    )
    assert r.status_code == 201, r.text


def test_oversized_body_is_refused(harness: Harness) -> None:
    big = "x" * (3 * 2**20)
    r = harness.call("admin", "POST", "/institutions", json_body={"name": big})
    assert r.status_code == 413


def test_bad_bodies_are_400_and_never_echo_input(harness: Harness) -> None:
    r = harness.call("admin", "POST", "/institutions", json_body={"name": "A", "evil": "SECRETVAL"})
    assert r.status_code == 400
    assert "SECRETVAL" not in r.text
    assert r.json()["error"] == "E_VALIDATION"
    r2 = harness.call(
        "admin",
        "POST",
        "/institutions",
        data="not json",
        headers={"Content-Type": "application/json"},
    )
    assert r2.status_code == 400


def test_unknown_route_and_method_are_generic(harness: Harness) -> None:
    assert harness.call("admin", "GET", "/nothing/here").json()["error"] == "E_NOT_FOUND"
    assert harness.call("admin", "DELETE", "/institutions").status_code in (404, 405)


@pytest.mark.parametrize("path", ["/accounts/abc", "/accounts/1/../../etc"])
def test_malformed_ids_do_not_reach_a_handler(harness: Harness, path: str) -> None:
    assert harness.call("guest", "GET", path).status_code in (404, 403)


def test_no_inline_style_script_handlers_in_templates() -> None:
    root = Path(__file__).resolve().parents[2] / "app"
    for tpl in root.rglob("*.html"):
        text = tpl.read_text("utf-8")
        assert "style=" not in text, tpl
        assert "x-html" not in text, tpl
        assert "hx-on" not in text, tpl
        assert "javascript:" not in text, tpl
        for tag in re.findall(r"<script[^>]*>", text):
            assert "nonce=" in tag, (tpl, tag)


def test_ingress_mode_builds_for_other_clients(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "d", Mode.STANDALONE)
    assert h.call("anon", "GET", "/healthz").status_code == 200
    h.services.engine.dispose()


def test_unhandled_errors_are_a_generic_500_with_headers_and_no_detail(
    harness: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.routes import system

    async def boom(*_a: object, **_k: object) -> object:
        raise RuntimeError("SECRET-DETAIL /etc/passwd")

    monkeypatch.setattr(
        system, "_check_rate_limit", lambda: (_ for _ in ()).throw(RuntimeError("SECRET-DETAIL"))
    )
    r = harness.call("admin", "POST", "/export/data", json_body={"confirmation": "confirmar"})
    assert r.status_code == 500
    assert r.json()["error"] == "E_INTERNAL" and len(r.json()["cid"]) == 16
    assert "SECRET-DETAIL" not in r.text and "Traceback" not in r.text
    check_headers(harness, {k.lower(): v for k, v in r.headers.items()})


def test_logs_never_carry_names_amounts_or_identities(
    harness: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level("DEBUG")
    names = ("SENTINELINSTITUTION", "SENTINELHOLDER")
    harness.call("admin", "POST", "/institutions", json_body={"name": names[0]})
    harness.call("admin", "POST", "/holders", json_body={"display_name": names[1]})
    harness.call("admin", "GET", "/institutions", headers=JSON)
    harness.call("viewer", "POST", "/institutions", json_body={"name": "SENTINELDENIED"})
    text = caplog.text + " ".join(str(getattr(r, "caudal_fields", "")) for r in caplog.records)
    for forbidden in (*names, "SENTINELDENIED", "alice", "bob", "carol"):
        assert forbidden not in text
