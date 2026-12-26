#!/usr/bin/env python3
"""Container liveness: the application accepts TCP connections on its port.

A plain connection, not an HTTP request: in the add-on, Ingress mode answers 403 to anything
that does not come from the Supervisor proxy, and in the standalone image with TLS off a
request with a foreign Host only gets the explanatory page. Exit 0 = healthy.
"""

from __future__ import annotations

import os
import socket
import sys


def main() -> int:
    try:
        port = int(os.environ.get("CAUDAL_PORT", "8099"))
        with socket.create_connection(("127.0.0.1", port), timeout=3):
            return 0
    except (OSError, ValueError):
        return 1


if __name__ == "__main__":
    sys.exit(main())
