"""TLS of the standalone mode (SPEC 9.2, THREAT_MODEL TLS-I1, TLS-S3).

``cert``: own certificate and key in ``/data/tls``; ``self-signed``: generated at the first start
(ECDSA P-256, 397 days, the names of ``allowed_hosts``) with its SHA-256 fingerprint in the log.
Files are ``0600`` in a ``0700`` directory. Nothing here is ever logged except the fingerprint.
"""

from __future__ import annotations

import ipaddress
import logging
import os
import ssl
import stat
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Final

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from app.auth.modes import TlsMode
from app.logging import log_event, log_for_operator

_log = logging.getLogger("caudal.tls")
CERT_NAME: Final = "cert.pem"
KEY_NAME: Final = "key.pem"
VALID_DAYS: Final = 397
MOZILLA_INTERMEDIATE: Final = (
    "ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:"
    "ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:"
    "ECDHE-ECDSA-CHACHA20-POLY1305:ECDHE-RSA-CHACHA20-POLY1305:"
    "DHE-RSA-AES128-GCM-SHA256:DHE-RSA-AES256-GCM-SHA384"
)


class TlsError(RuntimeError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class TlsFiles:
    cert: Path
    key: Path
    fingerprint: str  # SHA-256 of the DER certificate, hex with colons


def _fingerprint(cert: x509.Certificate) -> str:
    digest = cert.fingerprint(hashes.SHA256()).hex().upper()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def _write_private(path: Path, data: bytes) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    # `path` is always `<data dir>/tls/<fixed name>`: never a request value.
    fd = os.open(path, flags, 0o600)  # nosemgrep: caudal.no-user-path
    try:
        written = 0
        while written < len(data):
            written += os.write(fd, data[written:])
    finally:
        os.close(fd)


def _san(hosts: tuple[str, ...]) -> list[x509.GeneralName]:
    names: list[x509.GeneralName] = []
    for host in hosts:
        bare = host.strip("[]")
        try:
            names.append(x509.IPAddress(ipaddress.ip_address(bare)))
        except ValueError:
            names.append(x509.DNSName(host))
    return names


def generate_self_signed(tls_dir: Path, hosts: tuple[str, ...]) -> None:
    # P-256 is the curve fixed by SPEC 9.2 (equivalent to 3072-bit RSA; browsers all accept it).
    curve = ec.SECP256R1()
    # nosemgrep: python.cryptography.security.insufficient-ec-key-size.insufficient-ec-key-size
    key = ec.generate_private_key(curve)
    now = datetime.now(UTC)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "caudal")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(minutes=5))
        .not_valid_after(now + timedelta(days=VALID_DAYS))
        .add_extension(x509.SubjectAlternativeName(_san(hosts)), critical=False)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .sign(key, hashes.SHA256())
    )
    _write_private(
        tls_dir / KEY_NAME,
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
    )
    _write_private(tls_dir / CERT_NAME, cert.public_bytes(serialization.Encoding.PEM))


def _load_and_check(tls_dir: Path) -> TlsFiles:
    cert_path, key_path = tls_dir / CERT_NAME, tls_dir / KEY_NAME
    for path in (cert_path, key_path):
        if path.is_symlink() or not path.is_file():
            raise TlsError("E_TLS_MISSING")
        if stat.S_IMODE(path.stat().st_mode) & 0o077:
            raise TlsError("E_TLS_MODE")
    try:
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
    except (ValueError, TypeError):
        raise TlsError("E_TLS_INVALID") from None
    public = key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    if public != cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    ):
        raise TlsError("E_TLS_INVALID")
    if cert.not_valid_after_utc <= datetime.now(UTC):
        raise TlsError("E_TLS_EXPIRED")
    return TlsFiles(cert_path, key_path, _fingerprint(cert))


def prepare_tls(data_dir: Path, mode: TlsMode, hosts: tuple[str, ...]) -> TlsFiles | None:
    """The certificate files of ``cert`` / ``self-signed``; None for the other modes."""
    if mode not in (TlsMode.CERT, TlsMode.SELF_SIGNED):
        return None
    tls_dir = data_dir / "tls"
    if tls_dir.is_symlink():
        raise TlsError("E_TLS_MISSING")
    if mode is TlsMode.SELF_SIGNED:
        tls_dir.mkdir(mode=0o700, exist_ok=True)
        tls_dir.chmod(0o700)
        if not (tls_dir / CERT_NAME).exists() and not (tls_dir / KEY_NAME).exists():
            generate_self_signed(tls_dir, hosts)
            log_event(_log, logging.INFO, "TLS_SELF_SIGNED_CREATED")
    elif not tls_dir.is_dir():
        raise TlsError("E_TLS_MISSING")
    files = _load_and_check(tls_dir)
    log_for_operator(
        _log, logging.WARNING, "TLS_CERT_FINGERPRINT", sha256_fingerprint=files.fingerprint
    )
    return files


def uvicorn_tls_kwargs(files: TlsFiles) -> dict[str, str]:
    return {
        "ssl_certfile": str(files.cert),
        "ssl_keyfile": str(files.key),
        "ssl_ciphers": MOZILLA_INTERMEDIATE,
    }


def enforce_min_tls_version() -> None:
    """Make every TLS context that uvicorn builds refuse TLS older than 1.2 (ASVS 9.1.3).

    uvicorn exposes no minimum-version option and builds its context from the library defaults,
    which depend on the system's OpenSSL configuration; this pins it explicitly. Idempotent.
    """
    import uvicorn.config as uvicorn_config

    original = uvicorn_config.create_ssl_context
    if getattr(original, "caudal_min_tls", False):
        return

    def create(*args: object, **kwargs: object) -> ssl.SSLContext:
        ctx: ssl.SSLContext = original(*args, **kwargs)  # type: ignore[arg-type]
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        return ctx

    create.caudal_min_tls = True  # type: ignore[attr-defined]
    uvicorn_config.create_ssl_context = create
