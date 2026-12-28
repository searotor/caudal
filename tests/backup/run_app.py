"""``python -m app`` for the tests that need the real process: the same, with one thing changed by
each option. The options stay when the application starts again, as it repeats its arguments.

    --ingress          the Ingress proxy is at 127.0.0.1
    --fails-with NAME  the application does not start if there is an institution with this name
    --too-large        SIGKILL while it starts on restored files, as if it took too much memory
    --dies WHEN N      SIGKILL just before the N-th rename of a restoration; WHEN is ``before``
                       (the process where it is confirmed) or ``after`` (the start that follows)
"""

from __future__ import annotations

import argparse
import os
import signal
import sys
from pathlib import Path
from typing import Any


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ingress", action="store_true")
    parser.add_argument("--fails-with")
    parser.add_argument("--too-large", action="store_true")
    parser.add_argument("--dies", nargs=2)
    options = parser.parse_args()
    if options.ingress:
        from app.auth import modes

        modes.PROXY_IP = "127.0.0.1"  # type: ignore[misc]
    if options.dies:
        waiting = Path(os.environ["CAUDAL_DATA_DIR"], "restore").exists()
        when, at = options.dies
        if waiting == (when == "after"):
            left = [int(at)]

            def hook(event: str, args: tuple[Any, ...]) -> None:
                if event == "os.rename" and "/restore" in f"{args[0]} {args[1]}":
                    left[0] -= 1
                    if left[0] == 0:
                        os.kill(os.getpid(), signal.SIGKILL)

            sys.addaudithook(hook)
    from app import __main__ as entry

    if options.too_large and Path(os.environ["CAUDAL_DATA_DIR"], "restore").exists():
        create = entry.create_app

        def killed(config: Any) -> Any:
            create(config)
            os.kill(os.getpid(), signal.SIGKILL)

        entry.create_app = killed
    if options.fails_with:
        create_app = entry.create_app

        def fragile(config: Any) -> Any:
            from app.db import models as m

            app = create_app(config)
            with app.state.services.factory() as s:
                if s.query(m.Institution).filter_by(name=options.fails_with).count():
                    raise RuntimeError("invented failure")
            return app

        entry.create_app = fragile
    return entry.main()


if __name__ == "__main__":
    sys.exit(main())
