"""Unit tests of app/auth: policy, tokens, delays, modes, header text."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.auth.csrf import HmacCsrfTokens
from app.auth.ha import sanitize_header_text, typed_confirmation_ok
from app.auth.modes import (
    AddonOptions,
    Mode,
    detect_mode,
    load_addon_options,
    normalize_name,
    valid_ha_user_id,
    valid_ingress_path,
)
from app.auth.passwords import Argon2PasswordHasher, PasswordPolicyError, check_policy
from app.auth.sessions import ua_family
from app.auth.throttle import MAX_DELAY, delay_for
from app.auth.users import AuthError, check_username


def test_password_policy() -> None:
    check_policy("correct horse battery staple")
    check_policy("contraseña con eñes y acentos ✓✓")  # Unicode, no composition rules
    for bad, code in (
        ("short", "E_PASSWORD_SHORT"),
        ("abcd" * 33, "E_PASSWORD_LONG"),
        ("password1234", "E_PASSWORD_COMMON"),
        ("PASSWORD1234", "E_PASSWORD_COMMON"),
        ("aaaaaaaaaaaaaa", "E_PASSWORD_COMMON"),
    ):
        with pytest.raises(PasswordPolicyError) as err:
            check_policy(bad)
        assert err.value.code == code
    check_policy("".join(chr(97 + (i * 7) % 26) for i in range(128)))  # the maximum length
    with pytest.raises(PasswordPolicyError):
        check_policy("administrator1", "administrator1")


def test_hasher_is_peppered_argon2id_and_constant_shape() -> None:
    a = Argon2PasswordHasher(b"a" * 32, time_cost=1, memory_cost=8, parallelism=1)
    b = Argon2PasswordHasher(b"b" * 32, time_cost=1, memory_cost=8, parallelism=1)
    stored = a.hash("correct horse battery staple")
    assert stored.startswith("$argon2id$")
    assert a.verify(stored, "correct horse battery staple")
    assert not a.verify(stored, "wrong")
    assert not b.verify(stored, "correct horse battery staple")  # another pepper
    assert not a.verify("not a hash", "x")
    a.verify_dummy("anything")
    c = Argon2PasswordHasher(b"a" * 32, time_cost=2, memory_cost=8, parallelism=1)
    assert c.needs_rehash(stored)
    with pytest.raises(ValueError):
        Argon2PasswordHasher(b"short")
    default = Argon2PasswordHasher(b"a" * 32)
    assert "m=65536,t=3,p=4" in default.hash("x" * 12)  # RFC 9106 option 2


def test_csrf_tokens() -> None:
    now = [1000.0]
    tokens = HmacCsrfTokens(b"k" * 32, clock=lambda: now[0])
    token = tokens.issue("id1")
    assert tokens.verify("id1", token)
    assert not tokens.verify("id2", token)
    assert not tokens.verify("id1", token[:-1] + ("0" if token[-1] != "0" else "1"))
    for junk in ("", ".", "a.b", "1." + "0" * 64, "x" * 5000, "99999999999999." + "a" * 64):
        assert not tokens.verify("id1", junk)
    now[0] += 12 * 3600 + 1
    assert not tokens.verify("id1", token)
    with pytest.raises(ValueError):
        HmacCsrfTokens(b"short")


def test_delay_is_exponential_and_capped() -> None:
    seconds = [int(delay_for(n).total_seconds()) for n in range(0, 14)]
    assert seconds[:6] == [0, 1, 2, 4, 8, 16]
    assert delay_for(500) == MAX_DELAY


def test_mode_detection_needs_both_the_token_and_the_options() -> None:
    options = AddonOptions(admins=())
    assert detect_mode({"SUPERVISOR_TOKEN": "x"}, options) is Mode.INGRESS
    assert detect_mode({"SUPERVISOR_TOKEN": "x"}, None) is Mode.STANDALONE
    assert detect_mode({}, options) is Mode.STANDALONE
    assert detect_mode({"SUPERVISOR_TOKEN": ""}, options) is Mode.STANDALONE
    assert (
        detect_mode({"CAUDAL_MODE": "ingress", "CAUDAL_NO_AUTH": "1"}, options) is Mode.STANDALONE
    )


def test_addon_options_file(tmp_path: Path) -> None:
    path = tmp_path / "options.json"
    assert load_addon_options(path) is None
    path.write_text(json.dumps({"admins": ["Alice", "alice", " Bob "], "log_level": "info"}))
    assert load_addon_options(path) == AddonOptions(admins=("alice", "bob"))
    for bad in (
        {"admins": "alice"},
        {"admins": [1]},
        {"admins": [""]},
        {"admins": ["a"] * 1 + ["x" * 70]},
    ):
        path.write_text(json.dumps(bad))
        with pytest.raises(ValueError):
            load_addon_options(path)
    path.write_text("not json")
    with pytest.raises(ValueError):
        load_addon_options(path)


def test_header_validation() -> None:
    assert valid_ha_user_id("a" * 32) == "a" * 32
    for bad in (None, "", "A" * 32, "a" * 31, "z" * 32):
        assert valid_ha_user_id(bad) is None
    assert (
        valid_ingress_path("/api/hassio_ingress/abc-DEF_123") == "/api/hassio_ingress/abc-DEF_123"
    )
    for bad in (
        None,
        "/api/hassio_ingress/",
        "/api/hassio_ingress/a b",
        "//evil",
        "/api/hassio_ingress/a/../b",
        "/api/hassio_ingress/" + "a" * 129,
    ):
        assert valid_ingress_path(bad) is None


def test_header_text_is_sanitized() -> None:
    assert sanitize_header_text(None) is None
    assert sanitize_header_text("Ana\x00\n\u202eP\u00e9rez") == "AnaPérez"
    assert sanitize_header_text("x" * 100) == "x" * 64
    assert sanitize_header_text("  \x07 ") is None


def test_typed_confirmation_words() -> None:
    assert typed_confirmation_ok("confirmar") and typed_confirmation_ok(" CONFIRM ")
    for bad in (None, "", "yes", "confirmar!", 1, ["confirmar"]):
        assert not typed_confirmation_ok(bad)


def test_usernames_and_browser_family() -> None:
    assert check_username("  Alice  ") == "alice"
    assert normalize_name("ＡＬＩＣＥ") == "alice"
    for bad in ("ab", "x" * 65, "a\nb", "a b" + "\x00"):
        with pytest.raises(AuthError):
            check_username(bad)
    assert ua_family("Mozilla/5.0 ... Firefox/120.0") == "firefox"
    assert ua_family("Mozilla/5.0 Chrome/1 Safari/1") == "chrome"
    assert ua_family("curl/8") == "other"
    assert ua_family(None) is None
