"""``python -m app``: the entry point of the container (add-on and standalone).

Environment: ``CAUDAL_PORT`` (default 8099), ``CAUDAL_HOST`` (default 0.0.0.0, inside the
container), ``CAUDAL_DATA_DIR``, ``CAUDAL_TLS``, ``CAUDAL_ALLOWED_HOSTS``,
``CAUDAL_TRUSTED_PROXIES`` (see SPEC 9.2). uvicorn runs without ``proxy_headers`` and with an
empty ``forwarded_allow_ips`` (SPEC 9): ``X-Forwarded-*`` never changes the peer address; the
application reads them itself, only from the configured proxies.
"""

from __future__ import annotations

import gc
import logging
import os
import sys
import tempfile

import uvicorn

from app.api.app import create_app
from app.api.config import AppConfig, ConfigError
from app.auth.tls import TlsError, enforce_min_tls_version, uvicorn_tls_kwargs
from app.db.datadir import DataDirError
from app.db.engine import DatabaseStartupError
from app.logging import configure_logging, log_event

_log = logging.getLogger("caudal.main")
# Building a calculation creates hundreds of thousands of objects that stay: with the default
# (700, 10, 10) Python looked for unused cycles among them again and again. Memory did not grow.
GC_THRESHOLD = (200_000, 50, 100)


def main() -> int:
    configure_logging()
    gc.set_threshold(*GC_THRESHOLD)
    try:
        config = AppConfig.from_env(os.environ)
        port = int(os.environ.get("CAUDAL_PORT", "8099"))
        if not 1 <= port <= 65535:
            raise ConfigError("E_PORT")
        app = create_app(config)
    except (ConfigError, TlsError, DatabaseStartupError, DataDirError, ValueError) as exc:
        log_event(
            _log, logging.CRITICAL, "STARTUP_REFUSED", reason=getattr(exc, "code", "E_CONFIG")
        )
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
    uvicorn.run(
        app,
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
    return 0


if __name__ == "__main__":
    sys.exit(main())
