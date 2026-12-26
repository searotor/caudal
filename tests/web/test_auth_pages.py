"""Sign-in, setup, re-authentication, password and sessions screens."""

from __future__ import annotations

from pathlib import Path

from starlette.testclient import TestClient

from app.api.app import create_app
from app.api.config import AppConfig
from app.auth.modes import Mode
from tests.api.conftest import (  # noqa: F401 - fixtures
    Harness,
    fast_hasher,
    ingress,
    offline_http,
    standalone,
)
from tests.web.pagecheck import check_page

HTML = {"Accept": "text/html"}


def test_setup_and_login_pages_before_any_user(tmp_path: Path) -> None:
    app = create_app(
        AppConfig(mode=Mode.STANDALONE, data_dir=tmp_path / "data"),
        hasher=fast_hasher(),
        http=offline_http(),
    )
    assert app.state.services.setup is not None
    app.state.services.setup.ensure()
    client = TestClient(
        app,
        base_url="https://localhost",
        headers={"Origin": "https://localhost"},
        client=("127.0.0.1", 5000),
        raise_server_exceptions=False,
    )
    setup = client.get("/setup", headers=HTML)
    page = check_page(setup)
    assert page.h1_count == 1
    assert 'data-strength="meter-setup"' in setup.text
    assert "/static/js/auth.js" in setup.text
    login = client.get("/login?next=/accounts", headers=HTML)
    check_page(login)
    assert 'name="next" value="/accounts"' in login.text
    assert 'autocomplete="current-password"' in login.text
    assert "<nav" not in login.text  # no menu before signing in


def test_login_page_after_setup_and_open_redirect_is_dropped(standalone: Harness) -> None:  # noqa: F811
    r = standalone.call("anon", "GET", "/login?next=//evil.example/x", headers=HTML)
    check_page(r)
    assert "evil.example" not in r.text
    assert standalone.call("anon", "GET", "/setup", headers=HTML).status_code == 404


def test_password_and_sessions_pages(standalone: Harness) -> None:  # noqa: F811
    for who in ("admin", "viewer", "guest"):
        r = standalone.call(who, "GET", "/me/sessions", headers=HTML)
        page = check_page(r)
        assert page.h1_count == 1
        assert "This session" in r.text or "Esta sesión" in r.text
    r = standalone.call("viewer", "GET", "/me/password", headers=HTML)
    page = check_page(r)
    assert 'data-strength="meter-new"' in r.text
    assert 'data-match="f-new"' in r.text
    names = [a.get("name") for t, a in page.tags if t == "input" and a.get("name")]
    assert "repeat" not in names  # the typing check is never submitted
    assert {"current", "new", "csrf_token"} <= set(names)


def test_reauth_page_keeps_only_an_internal_next(standalone: Harness) -> None:  # noqa: F811
    r = standalone.call("admin", "GET", "/reauth?next=/export", headers=HTML)
    check_page(r)
    assert 'name="next" value="/export"' in r.text


def test_guest_in_standalone_sees_account_links_only(standalone: Harness) -> None:  # noqa: F811
    r = standalone.call("guest", "GET", "/", headers=HTML)
    check_page(r)
    assert "/logout" in r.text and "/me/sessions" in r.text
    assert "/accounts" not in r.text.split("<main")[1]


def test_ha_users_page_lists_the_users_with_confirmation_fields(ingress: Harness) -> None:  # noqa: F811
    r = ingress.call("admin", "GET", "/ha-users", headers=HTML)
    page = check_page(r)
    assert 'name="confirmation"' in r.text
    assert page.h1_count == 1
    assert ingress.call("viewer", "GET", "/ha-users", headers=HTML).status_code == 403
    assert ingress.call("guest", "GET", "/", headers=HTML).status_code == 200


def test_first_steps_page_renders(standalone: Harness) -> None:  # noqa: F811
    r = standalone.call("admin", "GET", "/welcome", headers=HTML)
    check_page(r)
