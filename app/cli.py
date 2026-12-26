"""``python -m app.cli``: administration inside the container (SPEC decision 22).

Works only with direct access to the container (``docker exec`` or the add-on shell) and to
``/data``: it opens the database and ``pepper.key`` itself and does not use the network.

* ``reset-password <username>``: sets a random initial password (shown once on standard output;
  valid for 72 h; the user must change it at the next sign-in), revokes the user's sessions and
  writes an audit row (actor ``system``, ``via: cli``). Use it when the only administrator has
  lost the password or after losing ``pepper.key`` (every password must be reset). A disabled
  user is refused unless ``--enable`` is given (enable and reset, both audited).
* ``revoke-sessions``: closes every session (for example after rotating ``secret.key`` or after
  a suspected leak).

It never runs as root: started as root it re-executes through ``/opt/caudal/drop.sh`` (UID
10001) or refuses (exit 2).

The password goes to stdout only. Log lines go to standard error and never contain it.
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path

from app.auth.passwords import Argon2PasswordHasher
from app.auth.sessions import SessionStore
from app.auth.setup import SetupToken
from app.auth.throttle import LoginThrottle
from app.auth.users import AuthError, UserService
from app.db.datadir import data_paths
from app.db.engine import (
    DatabaseStartupError,
    check_database,
    create_db_engine,
    make_session_factory,
)
from app.logging import configure_logging, log_event

_log = logging.getLogger("caudal.cli")
DROP_SCRIPT = Path("/opt/caudal/drop.sh")
_ROOT_REFUSED = (
    "E_CLI_ROOT: this command does not run as root. Run it as the application user:\n"
    "  docker exec <container> /opt/caudal/drop.sh python -m app.cli <command> ...\n"
)


_DB_CODES = {"E_DB_REVISION": "E_DB_MIGRATION", "E_DB_NO_MIGRATIONS": "E_DB_MIGRATION"}


def _drop_root() -> int | None:
    """As root: re-execute through drop.sh when it exists, else refuse (exit code 2)."""
    if os.geteuid() != 0:
        return None
    if DROP_SCRIPT.is_file():
        # Fixed script path plus this CLI's own argv; no shell, no user-controlled program.
        # nosemgrep: python.lang.security.audit.dangerous-os-exec-audit.dangerous-os-exec-audit
        os.execv(  # noqa: S606  # nosec B606
            str(DROP_SCRIPT), [str(DROP_SCRIPT), sys.executable, "-m", "app.cli", *sys.argv[1:]]
        )
    sys.stderr.write(_ROOT_REFUSED)
    return 2


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    refused = _drop_root()
    if refused is not None:
        return refused
    configure_logging()
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.StreamHandler):
            handler.setStream(sys.stderr)
    parser = argparse.ArgumentParser(prog="python -m app.cli", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    reset = sub.add_parser("reset-password", help="set a random initial password for a user")
    reset.add_argument("username")
    reset.add_argument(
        "--enable", action="store_true", help="enable the user first if it is disabled"
    )
    sub.add_parser("revoke-sessions", help="close every session")
    args = parser.parse_args(argv)
    environ = os.environ if env is None else env
    paths = data_paths(Path(environ.get("CAUDAL_DATA_DIR", "/data")))
    if not paths.db.is_file() or not paths.pepper_key.is_file():
        sys.stderr.write("E_NO_DATABASE\n")
        return 2
    engine = create_db_engine(paths.db)
    try:
        try:
            check_database(engine)
        except DatabaseStartupError as exc:
            code = _DB_CODES.get(exc.code, "E_DB_CORRUPT")  # closed codes only
            sys.stderr.write(code + "\n")
            return 2
        factory = make_session_factory(engine)
        sessions = SessionStore(factory)
        users = UserService(
            factory,
            Argon2PasswordHasher(paths.pepper_key.read_bytes()),
            LoginThrottle(factory),
            sessions,
            SetupToken(factory, env_token=None),
        )
        if args.command == "reset-password":
            try:
                initial = users.reset_password_by_name(args.username, enable=args.enable)
            except AuthError as exc:
                log_event(_log, logging.INFO, "CLI_RESET_REFUSED", reason=exc.code)
                sys.stderr.write(exc.code + "\n")
                return 1
            log_event(_log, logging.INFO, "CLI_PASSWORD_RESET")
            sys.stdout.write(initial + "\n")
            return 0
        count = sessions.revoke_all()
        log_event(_log, logging.INFO, "CLI_SESSIONS_REVOKED", count=count)
        sys.stdout.write(f"{count}\n")
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
