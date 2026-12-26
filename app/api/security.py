"""Security headers, CSP and cookies, exactly as THREAT_MODEL section 6, per mode."""

from __future__ import annotations

from typing import Final

from app.auth.modes import Mode, TlsMode

COOKIE_NAME: Final = "__Host-caudal_session"
CSRF_HEADER: Final = "x-csrf-token"
CSRF_FIELD: Final = "csrf_token"

PERMISSIONS_POLICY: Final = (
    "accelerometer=(), camera=(), display-capture=(), geolocation=(), gyroscope=(), hid=(), "
    "magnetometer=(), microphone=(), midi=(), payment=(), serial=(), usb=(), xr-spatial-tracking=()"
)


def csp(nonce: str, *, mode: Mode, upgrade: bool) -> str:
    """The Content-Security-Policy of the mode. No ``unsafe-inline`` or ``unsafe-eval``."""
    ingress = mode is Mode.INGRESS
    parts = [
        "default-src 'none'",
        f"script-src 'nonce-{nonce}'",
        f"style-src 'nonce-{nonce}'",
        "img-src 'self'",
        "font-src 'self'",
        "connect-src 'self'",
        "form-action 'self'",
        "frame-ancestors 'self'" if ingress else "frame-ancestors 'none'",
        "frame-src 'none'",
        "worker-src 'none'",
        "manifest-src 'none'" if ingress else "manifest-src 'self'",
        "object-src 'none'",
        "base-uri 'none'",
    ]
    if upgrade and not ingress:
        parts.append("upgrade-insecure-requests")
    return "; ".join(parts)


def security_headers(
    nonce: str, *, mode: Mode, tls: TlsMode, https: bool
) -> list[tuple[bytes, bytes]]:
    """Headers added to every response. ``tls`` is the effective TLS mode of the request."""
    ingress = mode is Mode.INGRESS
    upgrade = tls in (TlsMode.PROXY, TlsMode.CERT, TlsMode.SELF_SIGNED) and https
    items: list[tuple[str, str]] = [
        ("Content-Security-Policy", csp(nonce, mode=mode, upgrade=upgrade)),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        ("Cross-Origin-Resource-Policy", "same-origin"),
        ("Permissions-Policy", PERMISSIONS_POLICY),
        ("X-XSS-Protection", "0"),
        ("X-Frame-Options", "SAMEORIGIN" if ingress else "DENY"),
    ]
    if not ingress:
        items.append(("Cross-Origin-Opener-Policy", "same-origin"))
        # SPEC 9.2: with `proxy` the proxy sets HSTS; Caudal only with its own TLS.
        if tls in (TlsMode.CERT, TlsMode.SELF_SIGNED) and https:
            items.append(("Strict-Transport-Security", "max-age=31536000"))
    return [(k.lower().encode("ascii"), v.encode("ascii")) for k, v in items]


CLEAR_SITE_DATA: Final = '"cache", "cookies", "storage"'


def session_cookie(token: str) -> str:
    return f"{COOKIE_NAME}={token}; Path=/; Secure; HttpOnly; SameSite=Strict"


def expired_session_cookie() -> str:
    return f"{COOKIE_NAME}=; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=0"
