"""The application in a process of its own, and somebody who uses it through HTTP."""

from __future__ import annotations

import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import TracebackType
from typing import Any, Self

import httpx

from app.auth.modes import Mode
from tests.api.conftest import ha_headers
from tests.backup.support import CHUNK, CONFIRM, COPY_PASSWORD

SETUP_TOKEN = "0" * 32
USER, PASSWORD = "invented-admin", "a passphrase of the tests 42"


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


class Visitor:
    """An administrator who uses the installation at ``url``."""

    def __init__(self, url: str, mode: Mode, setup_token: str = SETUP_TOKEN) -> None:
        self.url, self.mode, self.setup_token = url, mode, setup_token
        headers = {"Accept": "application/json", "Origin": url}
        if mode is Mode.INGRESS:
            headers |= ha_headers("admin")
        self.http = httpx.Client(base_url=self.url, headers=headers, trust_env=False, timeout=60)
        # The session cookie is Secure and httpx does not take the loopback for safe, as a browser
        # does: it is sent by hand.
        self.http.event_hooks["response"].append(self._keep_session)

    def _keep_session(self, answer: httpx.Response) -> None:
        for line in answer.headers.get_list("set-cookie"):
            self.http.headers["Cookie"] = line.split(";", 1)[0]

    def _token(self, page: str) -> str:
        answer = self.http.get(page, headers={"Accept": "text/html"})
        found = re.search(r'name="csrf_token" value="([^"]+)"', answer.text)
        found = found or re.search(r'X-CSRF-Token": "([^"]+)"', answer.text)
        assert found, f"no CSRF token in {page}: {answer.status_code}"
        return found[1]

    def post(self, path: str, body: Any = None, *, page: str = "/institutions", **kw: Any) -> Any:
        headers = {"X-CSRF-Token": self._token(page)}
        return self.http.post(path, json=body, headers=headers, **kw)

    def first_admin(self) -> None:
        if self.mode is Mode.STANDALONE:
            body = {
                "token": self.setup_token,
                "username": USER,
                "password": PASSWORD,
                "locale": "en",
            }
            r = self.post("/setup", body, page="/setup")
            assert r.status_code == 200, r.text

    def sign_in(self, username: str = USER, password: str = PASSWORD) -> int:
        self.http.headers.pop("Cookie", None)
        body = {"username": username, "password": password}
        return int(self.post("/login", body, page="/login").status_code)

    def status(self) -> dict[str, Any]:
        found: dict[str, Any] = self.http.get("/backup/status.json").json()
        return found

    def _finished(self) -> None:
        while (state := self.status())["working"]:
            time.sleep(0.1)
        assert state["error"] is None, state

    def institutions(self) -> list[str]:
        text = self.http.get("/institutions").json()
        return sorted(r["name"] for r in text["institutions"])

    def add_institution(self, name: str) -> None:
        r = self.post("/institutions", {"name": name})
        assert r.status_code == 201, r.text

    def add_account(self) -> None:
        body = {"institution_id": 1, "name": "Invented", "type": "current", "currency": "EUR"}
        r = self.post("/accounts", body)
        assert r.status_code == 201, r.text

    def make_copy(self, target: Path) -> None:
        body = {"password": COPY_PASSWORD, "password_again": COPY_PASSWORD, **CONFIRM}
        r = self.post("/backup/create", body)
        assert r.status_code == 202, r.text
        self._finished()
        with self.http.stream("GET", "/backup/download") as answer, target.open("wb") as out:
            assert answer.status_code == 200
            for piece in answer.iter_bytes():
                out.write(piece)

    def send(self, copy: Path) -> None:
        """Upload it in pieces and open it."""
        r = self.post("/backup/restore/start", {"size": copy.stat().st_size})
        assert r.status_code == 201, r.text
        token = r.json()["upload"]
        headers = {"X-CSRF-Token": self._token("/institutions")}
        with copy.open("rb") as file:
            number = 0
            while piece := file.read(CHUNK):
                r = self.http.post(
                    "/backup/restore/chunk", headers=headers,
                    data={"upload": token, "number": str(number)}, files={"file": ("a", piece)},
                )  # fmt: skip
                assert r.status_code == 200, r.text
                number += 1
        r = self.post("/backup/restore/check", {"upload": token, "password": COPY_PASSWORD})
        assert r.status_code == 202, r.text
        self._finished()

    def confirm(self) -> None:
        r = self.post("/backup/restore/confirm", {"word": "restaurar", **CONFIRM})
        assert r.status_code == 202, r.text


class Running(Visitor):
    def __init__(self, root: Path, mode: Mode, *options: str, up: bool = True) -> None:
        root.mkdir(mode=0o700, exist_ok=True)
        self.root = root
        port = free_port()
        self.log = root.with_name(f"{root.name}.log")
        env = {
            **{k: v for k, v in os.environ.items() if not k.startswith("CAUDAL_")},
            "CAUDAL_PORT": str(port),
            "CAUDAL_HOST": "127.0.0.1",
            "CAUDAL_DATA_DIR": str(root),
        }
        if mode is Mode.INGRESS:
            (root / "options.json").write_text('{"admins": ["alice"]}', "utf-8")
            env["SUPERVISOR_TOKEN"] = "invented"
            options = ("--ingress", *options)
        else:
            env["CAUDAL_SETUP_TOKEN"] = SETUP_TOKEN
        with self.log.open("ab") as out:
            self.process = subprocess.Popen(  # noqa: S603
                [sys.executable, "-m", "tests.backup.run_app", *options],
                env=env, stdout=out, stderr=out, stdin=subprocess.DEVNULL,
            )  # fmt: skip
        super().__init__(f"http://127.0.0.1:{port}", mode)
        if up:
            self.wait_until_up()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self, kind: type[BaseException] | None, exc: BaseException | None, tb: TracebackType | None
    ) -> None:
        self.http.close()
        self.process.terminate()
        try:
            self.process.wait(30)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()

    # ------------------------------------------------------------------ waiting

    def wait_until_up(self, seconds: float = 60) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            assert self.process.poll() is None, self.log.read_text("utf-8")[-3000:]
            try:
                if httpx.get(f"{self.url}/healthz", trust_env=False, timeout=5).status_code == 200:
                    return
            except httpx.TransportError:
                pass
            time.sleep(0.1)
        raise AssertionError(self.log.read_text("utf-8")[-3000:])

    def wait_until_dead(self, seconds: float = 60) -> int:
        return self.process.wait(seconds)

    def wait_for_log(self, code: str, seconds: float = 60) -> None:
        end = time.monotonic() + seconds
        while code not in self.log.read_text("utf-8"):
            assert self.process.poll() is None, "the process ended"
            assert time.monotonic() < end, f"no {code} in the log"
            time.sleep(0.1)

    def peak_memory(self) -> int:
        """The most memory that it has had, in bytes."""
        status = Path(f"/proc/{self.process.pid}/status").read_text("utf-8")
        found = re.search(r"VmHWM:\s+(\d+) kB", status)
        assert found
        return int(found[1]) * 1024
