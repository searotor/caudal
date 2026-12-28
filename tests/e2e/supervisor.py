"""What the Ingress proxy of Home Assistant does, for the tests: it takes its prefix off, says who
the user is and refuses a request of more than 16 MiB."""

from __future__ import annotations

import http.client
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from tests.api.conftest import ha_headers

MOST_BYTES = 16 * 2**20
IDENTITY = ha_headers("admin")
PREFIX = IDENTITY["X-Ingress-Path"]
_HOP = {"connection", "transfer-encoding", "keep-alive"}


@contextmanager
def ingress(target: str) -> Iterator[str]:
    """The address of a proxy in front of the application at ``target``."""
    to = urlsplit(target)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *_args: object) -> None:
            return

        def _plain(self, status: int) -> None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True

        def _forward(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MOST_BYTES:
                self._plain(413)
                return
            body = self.rfile.read(length)
            if not self.path.startswith(PREFIX):
                self._plain(404)
                return
            headers = {k: v for k, v in self.headers.items() if k.lower() not in _HOP} | IDENTITY
            conn = http.client.HTTPConnection(to.hostname or "", to.port or 0, timeout=60)
            try:
                try:
                    path = self.path[len(PREFIX) :] or "/"
                    conn.request(self.command, path, body=body or None, headers=headers)
                    answer = conn.getresponse()
                except OSError:  # it is starting again
                    self._plain(502)
                    return
                self.send_response(answer.status)
                for key, value in answer.getheaders():
                    if key.lower() not in _HOP:
                        self.send_header(key, value)
                self.send_header("Connection", "close")
                self.end_headers()
                self.close_connection = True
                while piece := answer.read(2**16):
                    self.wfile.write(piece)
            finally:
                conn.close()

        do_GET = do_POST = _forward

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
