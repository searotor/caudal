"""``python -m app``: the entry point of the container (add-on and standalone).

Environment: ``CAUDAL_PORT`` (default 8099), ``CAUDAL_HOST`` (default 0.0.0.0, inside the
container), ``CAUDAL_DATA_DIR``, ``CAUDAL_TLS``, ``CAUDAL_ALLOWED_HOSTS``,
``CAUDAL_TRUSTED_PROXIES`` (see SPEC 9.2). uvicorn runs without ``proxy_headers`` and with an
empty ``forwarded_allow_ips`` (SPEC 9): ``X-Forwarded-*`` never changes the peer address; the
application reads them itself, only from the configured proxies.

A restoration (app/backup) closes the server and starts the application again in this same process
(``exec``: the container never stops, because the Supervisor does not start again an add-on that
ends). If the application does not start on the restored files, the next start goes back to the
ones it had.
"""

from __future__ import annotations

import gc
import logging
import os
import sys
import tempfile
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, NoReturn

import uvicorn

from app.api.app import create_app
from app.api.config import AppConfig, ConfigError
from app.auth.tls import TlsError, enforce_min_tls_version, uvicorn_tls_kwargs
from app.backup.place import finish, give_up
from app.db.datadir import DataDirError, data_paths
from app.db.engine import DatabaseStartupError
from app.db.premigrate import remove_copies
from app.logging import configure_logging, log_event

_log = logging.getLogger("caudal.main")
# Building a calculation creates hundreds of thousands of objects that stay: with the default
# (700, 10, 10) Python looked for unused cycles among them again and again. Memory did not grow.
GC_THRESHOLD = (200_000, 50, 100)
STARTUP_FAILURE = 3  # the exit code of uvicorn when it cannot serve
RESTART_GRACE_SECONDS = 10  # what a request in progress may delay the start after a restoration


class _Server(uvicorn.Server):
    """uvicorn, telling when it is up and able to close to start again."""

    restarting = False

    def __init__(self, config: uvicorn.Config, on_started: Callable[[], None]) -> None:
        super().__init__(config)
        self._on_started = on_started

    async def startup(self, sockets: Any = None) -> None:
        await super().startup(sockets)
        if self.started:
            self._on_started()

    def restart(self) -> None:
        self.restarting = True
        self.config.timeout_graceful_shutdown = RESTART_GRACE_SECONDS
        self.should_exit = True


def _start_again(environment: Mapping[str, str]) -> NoReturn:
    """The same program with the environment it was started with: the application removes the
    secrets from its own when it has read them."""
    log_event(_log, logging.INFO, "STARTING_AGAIN")
    sys.stdout.flush()
    # Our own interpreter and arguments; no shell and nothing chosen by a user.
    # nosemgrep: python.lang.security.audit.dangerous-os-exec-audit.dangerous-os-exec-audit
    os.execve(sys.executable, [sys.executable, *sys.orig_argv[1:]], dict(environment))  # noqa: S606  # nosec B606


def _up(data_dir: Path) -> None:
    """Serving: if this is a restored installation there is no way back from here, and no copy of
    the one it replaced stays in the data directory."""
    if finish(data_dir):
        remove_copies(data_paths(data_dir).db)


def _serve(app: Any, data_dir: Path, **options: Any) -> bool:
    """Serve until told to stop; True if it is to start again."""
    server = _Server(uvicorn.Config(app, **options), lambda: _up(data_dir))
    app.state.services.backups.restart = server.restart
    try:
        server.run()
    except KeyboardInterrupt:
        return False
    if not server.started:
        sys.exit(STARTUP_FAILURE)
    app.state.services.engine.dispose()
    return server.restarting


def main() -> int:
    environment = dict(os.environ)
    configure_logging()
    gc.set_threshold(*GC_THRESHOLD)
    config = None
    try:
        config = AppConfig.from_env(os.environ)
        port = int(os.environ.get("CAUDAL_PORT", "8099"))
        if not 1 <= port <= 65535:
            raise ConfigError("E_PORT")
        app = create_app(config)
    except Exception as exc:
        known = isinstance(
            exc, ConfigError | TlsError | DatabaseStartupError | DataDirError | ValueError
        )
        reason = getattr(exc, "code", "E_CONFIG") if known else "E_UNHANDLED"
        log_event(_log, logging.CRITICAL, "STARTUP_REFUSED", reason=reason)
        if config is not None and give_up(config.data_dir):
            _start_again(environment)
        if not known:
            raise
        return 1
    services = app.state.services
    # Uploads spooled by the multipart parser go to /data/tmp, not to /tmp (THREAT_MODEL CON-E2).
    tempfile.tempdir = str(services.paths.tmp)
    cert, key, ciphers = None, None, None
    if services.tls_files is not None:
        enforce_min_tls_version()
        tls = uvicorn_tls_kwargs(services.tls_files)
        cert, key, ciphers = tls["ssl_certfile"], tls["ssl_keyfile"], tls["ssl_ciphers"]
    log_event(_log, logging.INFO, "LISTENING", tls_on=services.tls_files is not None)
    try:
        again = _serve(
            app,
            config.data_dir,
            host=os.environ.get("CAUDAL_HOST", "0.0.0.0"),  # noqa: S104  # nosec B104 - inside the container
            port=port,
            proxy_headers=False,
            forwarded_allow_ips="",
            server_header=False,
            date_header=True,
            access_log=False,
            log_config=None,
            ssl_certfile=cert,
            ssl_keyfile=key,
            ssl_ciphers=ciphers if ciphers is not None else "TLSv1",
        )
    except (SystemExit, Exception):  # it did not get to serve: its own start failed
        if give_up(config.data_dir):
            _start_again(environment)
        raise
    if again:
        _start_again(environment)
    return 0


if __name__ == "__main__":
    sys.exit(main())
