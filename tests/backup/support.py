"""An installation with invented data, an empty one, and the way between them through the routes."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

from app.auth.modes import Mode
from app.backup.service import Contents, contents
from app.db import models as m
from tests.api.conftest import Harness, build_harness

COPY_PASSWORD = "marea baja en octubre 7"
CHUNK = 8 * 2**20
CONFIRM = {"confirmation": "confirmar"}  # asked for by A+R in Home Assistant only


def fill(h: Harness, name: str = "Invented Bank") -> None:
    """Two accounts and three movements, all invented."""
    with h.services.factory.begin() as s:
        bank = m.Institution(name=name)
        s.add(bank)
        s.flush()
        for n in (1, 2):
            s.add(
                m.Account(
                    institution_id=bank.id, name=f"Invented {n}", type=m.AccountType.CURRENT,
                    currency="EUR", cash_tracking=True, counts_as_liquidity=True,
                )
            )  # fmt: skip
    for day, amount in (("2023-01-03", "100"), ("2024-05-06", "25.50"), ("2025-12-22", "3")):
        body = {
            "account_id": 1, "type": "contribution", "trade_date": day, "amount": amount,
            "currency": "EUR", "description": "Invented movement",
        }  # fmt: skip
        r = h.call("admin", "POST", "/movements", json_body=body)
        assert r.status_code == 201, r.text


def post(h: Harness, path: str, body: dict[str, Any], who: str = "admin") -> Any:
    return h.call(who, "POST", path, json_body=body, headers={"Accept": "application/json"})


def status(h: Harness, who: str = "admin") -> dict[str, Any]:
    h.services.backups.wait()
    found: dict[str, Any] = h.call(who, "GET", "/backup/status.json").json()
    return found


def make_copy(h: Harness, *, provider_keys: bool = True, password: str = COPY_PASSWORD) -> bytes:
    body = {
        "password": password, "password_again": password, "provider_keys": provider_keys,
        **CONFIRM,
    }  # fmt: skip
    r = post(h, "/backup/create", body)
    assert r.status_code == 202, r.text
    assert status(h)["error"] is None
    r = h.call("admin", "GET", "/backup/download")
    assert r.status_code == 200
    data: bytes = r.content
    return data


def send(h: Harness, data: bytes, chunk: int = CHUNK) -> str:
    """Upload in pieces; the token of the upload."""
    r = post(h, "/backup/restore/start", {"size": len(data)})
    assert r.status_code == 201, r.text
    token: str = r.json()["upload"]
    for number, at in enumerate(range(0, len(data), chunk)):
        r = send_piece(h, token, number, data[at : at + chunk])
        assert r.status_code == 200, r.text
    return token


def send_piece(h: Harness, token: str, number: int, data: bytes, who: str = "admin") -> Any:
    return h.call(
        who, "POST", "/backup/restore/chunk",
        data={"upload": token, "number": str(number)},
        files={"file": ("copy.caudal", data, "application/octet-stream")},
        headers={"Accept": "application/json"},
    )  # fmt: skip


def check(h: Harness, token: str, password: str = COPY_PASSWORD) -> dict[str, Any] | None:
    """Ask to open what was sent; the error, or None."""
    r = post(h, "/backup/restore/check", {"upload": token, "password": password})
    if r.status_code != 202:
        refused: dict[str, Any] = r.json()
        return refused
    error: dict[str, Any] | None = status(h)["error"]
    return error


def preview(h: Harness) -> dict[str, Any]:
    r = h.call("admin", "GET", "/backup/restore", headers={"Accept": "application/json"})
    found: dict[str, Any] = r.json()["preview"]
    return found


def confirm(h: Harness, *, both: bool = False) -> None:
    r = post(h, "/backup/restore/confirm", {"word": "restaurar", "both": both, **CONFIRM})
    assert r.status_code == 202, r.text
    assert status(h)["error"] is None


def restore(h: Harness, data: bytes, *, both: bool = False) -> None:
    assert check(h, send(h, data)) is None
    confirm(h, both=both)
    h.services.engine.dispose()


def reopen(root: Path, mode: Mode, today: date | None = None) -> Any:
    """The application of the next start, without signing anybody in or adding anything."""
    from app.api.app import create_app
    from tests.api.conftest import _config, fast_hasher, offline_catalog_http, offline_http

    options: dict[str, Any] = {} if today is None else {"today": lambda: today}
    return create_app(
        _config(root, mode), hasher=fast_hasher(), http=offline_http(),
        catalog_http=offline_catalog_http, **options,
    )  # fmt: skip


def installation(root: Path, mode: Mode, *, data: bool = False) -> Harness:
    h = build_harness(root, mode)
    if data:
        fill(h)
    return h


def contents_of(h: Harness) -> Contents:
    return contents(h.services.factory)
