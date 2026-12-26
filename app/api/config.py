"""Run configuration from the environment (SPEC 8.6, 9, 9.2)."""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from app.auth.modes import (
    LOOPBACK_HOSTS,
    AddonOptions,
    Mode,
    TlsMode,
    detect_mode,
    load_addon_options,
)

DEFAULT_ALLOWED_HOSTS: Final = ("localhost", "127.0.0.1")
VERSION: Final = "1.0.0"
# AGPL-3.0 section 13: where the source is offered. Whoever runs a modified version over a
# network changes this address to their own (docs/RELEASE.md).
SOURCE_URL: Final = "https://github.com/searotor/caudal"
_HOST_RE: Final = re.compile(
    r"(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(?:\.[A-Za-z0-9-]{1,63})*"
)


class ConfigError(RuntimeError):
    """The configuration is refused and the application does not start (closed code)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def validate_allowed_hosts(hosts: Sequence[str]) -> tuple[str, ...]:
    """Exact host names or IPs; a wildcard (or anything else) refuses to start (SPEC 9.2)."""
    out: list[str] = []
    for raw in hosts:
        host = raw.strip().lower()
        if not host:
            continue
        if "*" in host or host.startswith("."):
            raise ConfigError("E_ALLOWED_HOSTS_WILDCARD")
        bare = host.strip("[]")
        try:
            ipaddress.ip_address(bare)
            ok = True
        except ValueError:
            ok = _HOST_RE.fullmatch(host) is not None
        if not ok or len(host) > 253:
            raise ConfigError("E_ALLOWED_HOSTS_INVALID")
        normal = f"[{bare}]" if ":" in bare else host
        if normal not in out:
            out.append(normal)
    return tuple(out)


def validate_trusted_proxies(values: Sequence[str]) -> tuple[str, ...]:
    """Exact IP addresses: no networks, no wildcards (THREAT_MODEL TLS-S2)."""
    out: list[str] = []
    for raw in values:
        text = raw.strip()
        if not text:
            continue
        try:
            out.append(str(ipaddress.ip_address(text)))
        except ValueError:
            raise ConfigError("E_TRUSTED_PROXIES_INVALID") from None
    return tuple(out)


@dataclass(frozen=True)
class AppConfig:
    mode: Mode
    data_dir: Path
    tls: TlsMode = TlsMode.OFF
    allowed_hosts: tuple[str, ...] | None = None  # None: from the `allowed_hosts` setting
    trusted_proxies: tuple[str, ...] = ()
    addon_options: AddonOptions | None = None
    setup_token: str | None = None
    accept_new_keys: bool = False  # start with new keys over a database that lost them
    version: str = VERSION
    extra: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.mode is Mode.INGRESS and self.addon_options is None:
            raise ConfigError("E_INGRESS_NO_OPTIONS")
        if self.mode is Mode.STANDALONE:
            if self.tls is TlsMode.PROXY and not self.trusted_proxies:
                raise ConfigError("E_TLS_PROXY_NEEDS_PROXIES")
            if self.allowed_hosts is not None:
                validate_allowed_hosts(self.allowed_hosts)

    def effective_hosts(self, setting_hosts: Sequence[str] | None = None) -> tuple[str, ...]:
        """Hosts accepted by the host check. ``off`` is fixed to loopback (AUT-S5)."""
        if self.tls is TlsMode.OFF:
            return LOOPBACK_HOSTS
        hosts = self.allowed_hosts
        if hosts is None:
            hosts = validate_allowed_hosts(setting_hosts or DEFAULT_ALLOWED_HOSTS)
        return hosts

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> AppConfig:
        data_dir = Path(env.get("CAUDAL_DATA_DIR", "/data"))
        options_path = Path(env.get("CAUDAL_ADDON_OPTIONS", str(data_dir / "options.json")))
        try:
            options = load_addon_options(options_path)
        except ValueError:
            raise ConfigError("E_ADDON_OPTIONS") from None
        mode = detect_mode(env, options)
        accept = env.get("CAUDAL_ACCEPT_NEW_KEYS", "").strip().lower() in {"1", "true"}
        if mode is Mode.INGRESS:
            accept = accept or (options is not None and options.accept_new_keys)
            return cls(mode=mode, data_dir=data_dir, addon_options=options, accept_new_keys=accept)
        try:
            tls = TlsMode(env.get("CAUDAL_TLS", "off"))
        except ValueError:
            raise ConfigError("E_TLS_MODE") from None
        hosts_env = env.get("CAUDAL_ALLOWED_HOSTS")
        hosts = validate_allowed_hosts(hosts_env.split(",")) if hosts_env else None
        proxies = validate_trusted_proxies(env.get("CAUDAL_TRUSTED_PROXIES", "").split(","))
        return cls(
            mode=mode,
            data_dir=data_dir,
            tls=tls,
            allowed_hosts=hosts,
            trusted_proxies=proxies,
            setup_token=env.get("CAUDAL_SETUP_TOKEN") or None,
            accept_new_keys=accept,
        )
