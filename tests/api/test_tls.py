"""Criterion 2c: TLS modes of the standalone mode (SPEC 9.2)."""

from __future__ import annotations

import hashlib
import logging
import os
import ssl
import stat
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from app.api.app import create_app
from app.api.config import AppConfig, ConfigError, validate_allowed_hosts
from app.auth.modes import Mode, TlsMode
from app.auth.tls import TlsError, uvicorn_tls_kwargs
from tests.api.conftest import fast_hasher

JSON = {"Accept": "application/json"}


def app_for(tmp: Path, tls: TlsMode, **kw: object) -> object:
    return create_app(
        AppConfig(mode=Mode.STANDALONE, data_dir=tmp, tls=tls, **kw),  # type: ignore[arg-type]
        hasher=fast_hasher(),
    )


def client(app: object, host: str, peer: str = "127.0.0.1", https: bool = True) -> TestClient:
    scheme = "https" if https else "http"
    return TestClient(
        app,  # type: ignore[arg-type]
        base_url=f"{scheme}://{host}",
        headers={"Origin": f"{scheme}://{host}"},
        client=(peer, 1000),
        raise_server_exceptions=False,
    )


def test_off_serves_only_loopback_hosts_and_an_explanatory_page(tmp_path: Path) -> None:
    app = app_for(tmp_path / "d", TlsMode.OFF)
    for host in ("localhost", "127.0.0.1", "[::1]", "localhost:8099"):
        assert client(app, host, https=False).get("/healthz").status_code == 200, host
    for host in ("192.168.1.20", "caudal.lan", "evil.example"):
        c = client(app, host, https=False)
        for path in ("/login", "/setup", "/"):
            r = c.get(path, headers={"Accept": "text/html"})
            assert r.status_code == 400, (host, path)
            assert "<form" not in r.text and 'type="password"' not in r.text
            assert "CAUDAL_TLS" in r.text
    # a forged Host: localhost reaches the app, but /setup still needs the one-time token
    r = client(app, "localhost", https=False).post("/setup", json={})
    assert r.status_code == 403  # no CSRF token: the body is never looked at


def test_wildcards_in_allowed_hosts_refuse_to_start() -> None:
    for bad in ("*", "*.lan", ".lan", "a*b", "bad host", "ex ample.com"):
        with pytest.raises(ConfigError):
            validate_allowed_hosts([bad])
    with pytest.raises(ConfigError):
        AppConfig.from_env({"CAUDAL_TLS": "cert", "CAUDAL_ALLOWED_HOSTS": "*"})
    with pytest.raises(ConfigError):
        AppConfig(mode=Mode.STANDALONE, data_dir=Path("/x"), allowed_hosts=("*.example.com",))
    assert validate_allowed_hosts(["Caudal.LAN", "10.0.0.2", "::1"]) == (
        "caudal.lan",
        "10.0.0.2",
        "[::1]",
    )


def test_wildcard_in_the_stored_setting_refuses_to_start(tmp_path: Path) -> None:
    import json

    from app.db import models as m
    from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head

    data = tmp_path / "d"
    data.mkdir()
    engine = create_db_engine(data / "caudal.db")
    upgrade_to_head(engine)
    with make_session_factory(engine).begin() as s:
        s.add(m.Setting(key="allowed_hosts", value=json.dumps(["*"])))
    engine.dispose()
    with pytest.raises(ConfigError):
        app_for(data, TlsMode.CERT)


def test_proxy_needs_trusted_proxies() -> None:
    with pytest.raises(ConfigError):
        AppConfig(mode=Mode.STANDALONE, data_dir=Path("/x"), tls=TlsMode.PROXY)
    with pytest.raises(ConfigError):
        AppConfig.from_env({"CAUDAL_TLS": "proxy", "CAUDAL_TRUSTED_PROXIES": "10.0.0.0/8"})
    with pytest.raises(ConfigError):
        AppConfig.from_env({"CAUDAL_TLS": "proxy", "CAUDAL_TRUSTED_PROXIES": "*"})
    with pytest.raises(ConfigError):
        AppConfig.from_env({"CAUDAL_TLS": "wat"})
    cfg = AppConfig.from_env(
        {"CAUDAL_TLS": "proxy", "CAUDAL_TRUSTED_PROXIES": "10.0.0.2, 10.0.0.3"}
    )
    assert cfg.trusted_proxies == ("10.0.0.2", "10.0.0.3")


def test_proxy_trusts_forwarded_proto_only_from_the_proxy(tmp_path: Path) -> None:
    app = app_for(
        tmp_path / "d",
        TlsMode.PROXY,
        trusted_proxies=("10.0.0.2",),
        allowed_hosts=("caudal.lan",),
    )
    via_proxy = client(app, "caudal.lan", peer="10.0.0.2", https=False)
    r = via_proxy.get("/healthz", headers={"X-Forwarded-Proto": "https"})
    assert r.status_code == 200
    assert "upgrade-insecure-requests" in r.headers["content-security-policy"]
    assert "strict-transport-security" not in r.headers  # SPEC 9.2: the proxy sets it
    # no X-Forwarded-Proto: treated as `off`, so only loopback hosts
    r2 = via_proxy.get("/healthz")
    assert r2.status_code == 400
    # a client that is not the proxy, forging the header: also `off`
    stranger = client(app, "caudal.lan", peer="10.0.0.99", https=False)
    r3 = stranger.get("/healthz", headers={"X-Forwarded-Proto": "https"})
    assert r3.status_code in (400, 403)
    assert "upgrade-insecure-requests" not in r3.headers["content-security-policy"]


def test_forwarded_for_is_only_used_from_the_configured_proxy(tmp_path: Path) -> None:
    app = app_for(
        tmp_path / "d", TlsMode.PROXY, trusted_proxies=("10.0.0.2",), allowed_hosts=("caudal.lan",)
    )
    from app.api.edge import EdgeMiddleware

    edge = EdgeMiddleware(lambda *a: None, config=app.state.services.config, hosts=("caudal.lan",))  # type: ignore[arg-type]
    base = {"headers": [(b"x-forwarded-for", b"203.0.113.9")], "type": "http"}
    assert edge._client_ip({**base, "client": ("10.0.0.2", 1)}) == "203.0.113.9"
    assert edge._client_ip({**base, "client": ("10.0.0.99", 1)}) == "10.0.0.99"


def test_cert_mode_does_not_start_without_valid_files(tmp_path: Path) -> None:
    data = tmp_path / "d"
    with pytest.raises(TlsError) as err:
        app_for(data, TlsMode.CERT, allowed_hosts=("caudal.lan",))
    assert err.value.code == "E_TLS_MISSING"
    # a pair generated by self-signed mode is accepted as `cert` when private
    other = tmp_path / "other"
    app_for(other, TlsMode.SELF_SIGNED, allowed_hosts=("caudal.lan",))
    tls_dir = data / "tls"
    tls_dir.mkdir(mode=0o700)
    for name in ("cert.pem", "key.pem"):
        (tls_dir / name).write_bytes((other / "tls" / name).read_bytes())
        (tls_dir / name).chmod(0o644)
    with pytest.raises(TlsError) as err:
        app_for(data, TlsMode.CERT, allowed_hosts=("caudal.lan",))
    assert err.value.code == "E_TLS_MODE"
    for name in ("cert.pem", "key.pem"):
        (tls_dir / name).chmod(0o600)
    (tls_dir / "cert.pem").write_text("not a certificate")
    with pytest.raises(TlsError) as err:
        app_for(data, TlsMode.CERT, allowed_hosts=("caudal.lan",))
    assert err.value.code == "E_TLS_INVALID"


def test_self_signed_creates_private_files_and_logs_the_fingerprint(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    data = tmp_path / "d"
    app = app_for(data, TlsMode.SELF_SIGNED, allowed_hosts=("caudal.lan", "10.0.0.5"))
    tls_dir = data / "tls"
    assert stat.S_IMODE(tls_dir.stat().st_mode) == 0o700
    for name in ("cert.pem", "key.pem"):
        assert stat.S_IMODE((tls_dir / name).stat().st_mode) == 0o600
    pem = (tls_dir / "cert.pem").read_text()
    der = ssl.PEM_cert_to_DER_cert(pem)
    expected = hashlib.sha256(der).hexdigest().upper()
    expected = ":".join(expected[i : i + 2] for i in range(0, len(expected), 2))
    logged = [
        r.caudal_fields["sha256_fingerprint"]  # type: ignore[attr-defined]
        for r in caplog.records
        if hasattr(r, "caudal_fields") and "sha256_fingerprint" in r.caudal_fields
    ]
    assert logged == [expected]
    # the key is never logged
    assert "PRIVATE KEY" not in caplog.text
    # restarting keeps the same certificate (regenerated only by deleting the file)
    app_for(data, TlsMode.SELF_SIGNED, allowed_hosts=("caudal.lan", "10.0.0.5"))
    assert (tls_dir / "cert.pem").read_text() == pem
    kwargs = uvicorn_tls_kwargs(app.state.services.tls_files)  # type: ignore[attr-defined]
    assert kwargs["ssl_certfile"].endswith("cert.pem")
    assert "ECDHE" in kwargs["ssl_ciphers"]
    # ECDSA P-256, 397 days, the names of allowed_hosts
    from cryptography import x509
    from cryptography.hazmat.primitives.asymmetric import ec

    cert = x509.load_pem_x509_certificate(pem.encode())
    key = cert.public_key()
    assert isinstance(key, ec.EllipticCurvePublicKey) and key.curve.name == "secp256r1"
    assert (cert.not_valid_after_utc - cert.not_valid_before_utc).days in (397, 398)
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "caudal.lan" in san.get_values_for_type(x509.DNSName)
    assert [str(i) for i in san.get_values_for_type(x509.IPAddress)] == ["10.0.0.5"]


@pytest.mark.parametrize("tls", [TlsMode.CERT, TlsMode.SELF_SIGNED])
def test_hsts_only_with_own_tls(tmp_path: Path, tls: TlsMode) -> None:
    data = tmp_path / "d"
    if tls is TlsMode.CERT:
        seed = tmp_path / "seed"
        app_for(seed, TlsMode.SELF_SIGNED, allowed_hosts=("caudal.lan",))
        (data / "tls").mkdir(parents=True, mode=0o700)
        for name in ("cert.pem", "key.pem"):
            target = data / "tls" / name
            target.write_bytes((seed / "tls" / name).read_bytes())
            os.chmod(target, 0o600)
    app = app_for(data, tls, allowed_hosts=("caudal.lan",))
    r = client(app, "caudal.lan").get("/healthz")
    assert r.status_code == 200
    assert r.headers["strict-transport-security"] == "max-age=31536000"
    assert "includeSubDomains" not in r.headers["strict-transport-security"]
    assert "upgrade-insecure-requests" in r.headers["content-security-policy"]
    assert client(app, "evil.example").get("/healthz").status_code == 400  # allowed_hosts is exact


def test_hsts_not_in_off_or_proxy(tmp_path: Path) -> None:
    app = app_for(tmp_path / "d", TlsMode.OFF)
    r = client(app, "localhost", https=False).get("/healthz")
    assert "strict-transport-security" not in r.headers
    assert "upgrade-insecure-requests" not in r.headers["content-security-policy"]
