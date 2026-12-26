"""Helpers of the deployment tests: the Docker CLI, the Compose stack and a tiny HTTP client."""

from __future__ import annotations

import json
import re
import secrets
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

REPO = Path(__file__).resolve().parents[2]
COMPOSE_FILE = REPO / "docker" / "compose.example.yaml"
PASSWORD = "deploy test passphrase 42 xq"
USERNAME = "deploy-admin"


def docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    probe = subprocess.run(
        ["docker", "info", "--format", "{{.ServerVersion}}"],
        capture_output=True, text=True, check=False, timeout=60,
    )  # fmt: skip
    return probe.returncode == 0


def run(*args: str, check: bool = True, timeout: int = 300) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(args), capture_output=True, text=True, check=check, timeout=timeout)


# ------------------------------------------------------------------------------------ HTTP


@dataclass
class Reply:
    status: int
    headers: dict[str, str]
    body: str

    def json(self) -> Any:
        return json.loads(self.body)


def http(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> Reply:
    """One request to the loopback; redirects are not followed, a 4xx/5xx is a ``Reply``."""
    if not url.startswith("http://127.0.0.1:"):
        raise ValueError("loopback only")
    origin = "/".join(url.split("/", 3)[:3])  # sent by browsers; asked for on writes (audit H-2)
    sent = {"Accept": "application/json", "Origin": origin, **(headers or {})}
    with httpx.Client(trust_env=False, follow_redirects=False, timeout=30) as client:
        resp = client.request(method, url, json=body, headers=sent)
    out: dict[str, str] = {}
    for key, value in resp.headers.multi_items():
        low = key.lower()
        out[low] = f"{out[low]}\n{value}" if low in out else value
    return Reply(resp.status_code, out, resp.text)


def _csrf(page: str) -> str:
    found = re.search(r'X-CSRF-Token": "([^"]+)"', page) or re.search(
        r'name="csrf_token" value="([^"]+)"', page
    )
    assert found, "no CSRF token in the page"
    return found.group(1)


def _session_cookie(reply: Reply) -> str:
    for line in reply.headers.get("set-cookie", "").split("\n"):
        if line.lower().startswith("caudal"):  # the session cookie of the application
            return line.split(";", 1)[0]
    cookies = [ln.split(";", 1)[0] for ln in reply.headers.get("set-cookie", "").split("\n") if ln]
    assert cookies, "no session cookie"
    return cookies[0]


def create_first_admin(base: str, token: str) -> str:
    """POST /setup with the one-time token; returns the ``Cookie`` header of the session."""
    page = http(f"{base}/setup", headers={"Accept": "text/html"})
    assert page.status == 200, page.status
    reply = http(
        f"{base}/setup",
        method="POST",
        body={"token": token, "username": USERNAME, "password": PASSWORD, "locale": "en"},
        headers={"X-CSRF-Token": _csrf(page.body)},
    )
    assert reply.status == 200, (reply.status, reply.body[:200])
    return _session_cookie(reply)


def login(base: str) -> str:
    page = http(f"{base}/login", headers={"Accept": "text/html"})
    assert page.status == 200, page.status
    reply = http(
        f"{base}/login",
        method="POST",
        body={"username": USERNAME, "password": PASSWORD},
        headers={"X-CSRF-Token": _csrf(page.body)},
    )
    assert reply.status == 200, (reply.status, reply.body[:200])
    return _session_cookie(reply)


def summary(base: str, cookie: str) -> dict[str, Any]:
    """The summary figures of the home page (JSON) without the per-session notices."""
    reply = http(f"{base}/", headers={"Cookie": cookie})
    assert reply.status == 200, (reply.status, reply.body[:200])
    data: dict[str, Any] = reply.json()
    data.pop("notices", None)
    return data


# --------------------------------------------------------------------------- Compose stack


@dataclass
class Stack:
    """The standalone service exactly as ``docker/compose.example.yaml`` declares it.

    Only three things are replaced by an override file: the image (the one the job built), the
    published port (a free loopback one) and the one-time setup token (known to the test).
    """

    image: str
    port: int
    workdir: Path
    project: str = field(default_factory=lambda: f"caudal-deploy-{secrets.token_hex(4)}")
    setup_token: str = field(default_factory=lambda: secrets.token_hex(16))
    no_restart: bool = False  # only for the tests that expect the container to exit

    def __post_init__(self) -> None:
        override = (
            "services:\n  caudal:\n"
            f"    image: {self.image}\n"
            f'    ports: !override ["127.0.0.1:{self.port}:8099"]\n'
            f'    environment:\n      CAUDAL_SETUP_TOKEN: "{self.setup_token}"\n'
        )
        if self.no_restart:
            override += '    restart: "no"\n'
        self.override = self.workdir / f"{self.project}.override.yaml"
        self.override.write_text(override, "utf-8")

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def volume(self) -> str:
        return f"{self.project}_caudal-data"

    def compose(self, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        return run(
            "docker", "compose", "-p", self.project, "-f", str(COMPOSE_FILE),
            "-f", str(self.override), *args, check=check,
        )  # fmt: skip

    def create(self) -> None:
        self.compose("up", "--no-start")

    def up(self) -> None:
        self.compose("up", "-d", "--wait", "--wait-timeout", "120")

    def exec(self, script: str, check: bool = False) -> subprocess.CompletedProcess[str]:
        return self.compose("exec", "-T", "caudal", "sh", "-c", script, check=check)

    def container_id(self) -> str:
        return self.compose("ps", "-a", "-q", "caudal").stdout.strip()

    def inspect(self, fmt: str) -> str:
        return run("docker", "inspect", "--format", fmt, self.container_id()).stdout.strip()

    def logs(self) -> str:
        out = self.compose("logs", "--no-color", "caudal", check=False)
        return out.stdout + out.stderr

    def wait_healthy(self, timeout: float = 120) -> None:
        deadline = time.monotonic() + timeout
        status = ""
        while time.monotonic() < deadline:
            status = self.inspect("{{.State.Health.Status}}")
            if status == "healthy":
                return
            time.sleep(2)
        raise AssertionError(f"not healthy ({status}):\n{self.logs()[-2000:]}")

    def down(self, volumes: bool = True) -> None:
        args = ["down", "--timeout", "10"] + (["--volumes"] if volumes else [])
        self.compose(*args, check=False)
