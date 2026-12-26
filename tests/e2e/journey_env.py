"""Servers and helpers of the end-to-end journeys (SPEC 13, phase 6, criterion 1).

Two deployments of the same application, both over a FRESH database and both served by uvicorn:

* ``standalone``: the application as it is, reached directly on the loopback interface;
* ``ingress``: the application behind ``IngressProxy``, a small ASGI layer that plays the Home
  Assistant Supervisor: it serves everything under ``/api/hassio_ingress/<token>``, strips that
  prefix, presents the request from the peer ``172.30.32.2`` and injects the ``X-Remote-User-*``
  and ``X-Ingress-Path`` headers of the identity the browser context asks for with the header
  ``X-E2E-Identity``. The browser therefore exercises ``base_path`` in every link and fetch. The
  proxy first removes every identity header a client sent, as the real one does.

Everything is invented data (``demo/``); nothing is read from ``private/``.
"""

from __future__ import annotations

import re
import socket
import threading
import time
from collections.abc import Awaitable, Callable, MutableMapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Final

from app.api.app import create_app
from app.api.config import AppConfig
from app.auth.modes import PROXY_IP, AddonOptions, Mode
from tests.api.conftest import fast_hasher, offline_http
from tests.prices.fakes import FakeMarket, Series

TODAY: Final = date(2026, 1, 15)
SETUP_TOKEN: Final = "e2eSetupToken0123456789abcdef"
INGRESS_PREFIX: Final = "/api/hassio_ingress/e2eIngressToken123"
HA_IDS: Final = {"admin": "a" * 32, "viewer": "b" * 32, "guest": "c" * 32}
HA_NAMES: Final = {"admin": "alice", "viewer": "bob", "guest": "carol"}
ADMIN_PASSWORD: Final = "first admin passphrase 2026 qz"
VIEWER_PASSWORD: Final = "viewer own passphrase 2026 vw"
GUEST_PASSWORD: Final = "guest own passphrase 2026 gs"

Scope = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[MutableMapping[str, Any]]]
Send = Callable[[MutableMapping[str, Any]], Awaitable[None]]


class IngressProxy:
    """The Supervisor's Ingress proxy, as far as Caudal can tell (app/api/edge.py)."""

    def __init__(self, app: Callable[..., Awaitable[None]], prefix: str) -> None:
        self.app = app
        self.prefix = prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = str(scope["path"])
        if not (path == self.prefix or path.startswith(self.prefix + "/")):
            await send({"type": "http.response.start", "status": 404, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        inner = path[len(self.prefix) :] or "/"
        who = ""
        headers: list[tuple[bytes, bytes]] = []
        for key, value in scope["headers"]:
            low = key.lower()
            if low == b"x-e2e-identity":
                who = value.decode("latin-1")
            elif low.startswith(b"x-remote-user") or low in (
                b"x-ingress-path",
                b"x-forwarded-for",
            ):
                continue  # the real proxy overwrites them
            else:
                headers.append((key, value))
        if who in HA_IDS:
            headers += [
                (b"x-remote-user-id", HA_IDS[who].encode()),
                (b"x-remote-user-name", HA_NAMES[who].encode()),
                (b"x-remote-user-display-name", HA_NAMES[who].title().encode()),
                (b"x-ingress-path", self.prefix.encode()),
            ]
        new = dict(scope)
        new["path"] = inner
        new["raw_path"] = inner.encode()
        new["headers"] = headers
        new["client"] = (PROXY_IP, 40000)
        await self.app(new, receive, send)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass
class Deployment:
    """A running application in one mode, over a fresh database."""

    mode: Mode
    services: Any
    url: str  # what the browser opens; in ingress mode it ends with the ingress prefix
    stop: Callable[[], None]
    market: FakeMarket | None = None  # the recorded provider responses (no network)
    notes: dict[str, Any] = field(default_factory=dict)  # values the journeys hand to each other

    @property
    def ingress(self) -> bool:
        return self.mode is Mode.INGRESS

    def url_of(self, path: str) -> str:
        return self.url + path


def start(
    mode: Mode,
    data_dir: Path,
    *,
    market: FakeMarket | None = None,
    catalog_root: Path | None = None,
) -> Deployment:
    """Serve one deployment.

    ``market`` is the recorded provider answers of ``tests/prices/fakes.py``: it replaces the
    price client's transport, so no request ever leaves the machine (without it every provider
    answers 503). ``catalog_root`` is the community catalog of the deployment (an invented one).
    """
    import uvicorn

    http = market.client() if market is not None else offline_http()
    options: dict[str, Any] = {"http": http, "today": lambda: TODAY}
    if catalog_root is not None:
        options["catalog_root"] = catalog_root
    if mode is Mode.INGRESS:
        config = AppConfig(mode=mode, data_dir=data_dir, addon_options=AddonOptions(("alice",)))
    else:
        config = AppConfig(mode=mode, data_dir=data_dir, setup_token=SETUP_TOKEN)
    app = create_app(config, hasher=fast_hasher(), **options)
    if mode is Mode.STANDALONE:
        assert app.state.services.setup.ensure() == SETUP_TOKEN  # the token the operator would read
    asgi: Any = IngressProxy(app, INGRESS_PREFIX) if mode is Mode.INGRESS else app
    port = _free_port()
    uvi = uvicorn.Server(
        uvicorn.Config(
            asgi, host="127.0.0.1", port=port, log_config=None, access_log=False, lifespan="on"
        )
    )
    thread = threading.Thread(target=uvi.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not uvi.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert uvi.started, "the server did not start"
    services = app.state.services

    def stop() -> None:
        uvi.should_exit = True
        thread.join(timeout=10)
        services.engine.dispose()

    base = f"http://127.0.0.1:{port}"
    url = base + (INGRESS_PREFIX if mode is Mode.INGRESS else "")
    return Deployment(mode, services, url, stop, market)


def market_from_ledger(ledger: dict[str, Any]) -> FakeMarket:
    """Recorded provider answers for every instrument of the demo ledger, with its own prices:
    funds from the keyed provider (EODHD), ETFs and the rest from Yahoo (no key), like the
    phase 2 tests. The valuation after a download is therefore the oracle's."""
    market = FakeMarket(today=date.fromisoformat(ledger["period"]["end"]))
    for ins in ledger["instruments"]:
        series = Series(
            ins["currency"],
            {date.fromisoformat(d): Decimal(p) for d, p in ledger["prices"][str(ins["id"])]},
            name=ins["name"],
            isin=ins["isin"],
            ticker=ins["ticker"],
        )
        if provider_of(ins) == "eodhd":
            market.eodhd[symbol_of(ins)] = series
        else:
            market.yahoo[symbol_of(ins)] = series
    return market


def provider_of(instrument: dict[str, Any]) -> str:
    return "eodhd" if instrument["kind"] == "fund" else "yahoo"


def symbol_of(instrument: dict[str, Any]) -> str:
    if provider_of(instrument) == "eodhd":
        return f"{instrument['isin']}.EUFUND"
    return str(instrument["ticker"] or f"{instrument['isin']}.DE")


def first_access(dep: Deployment, who: str) -> None:
    """Home Assistant: the first request of a user makes it appear in the users screen."""
    import httpx

    got = httpx.get(dep.url_of("/"), headers={"X-E2E-Identity": who}, timeout=10)
    assert got.status_code == 200, (who, got.status_code)


# ----------------------------------------------------------------------------- demo file slices

_DATED = {
    # file name -> (encoding, regex of a data line capturing the date, date format)
    "banco_cuenta_corriente.csv": ("iso-8859-1", r"^(\d\d\.\d\d\.\d{4});", "%d.%m.%Y"),
    "tarjeta_credito_extracto.csv": ("utf-8", r"^(\d\d/\d\d/\d{4}),", "%d/%m/%Y"),
    "banco_cuenta_ahorro.csv": ("utf-8", r"^(\d{8})\|", "%Y%m%d"),
    "fondos_gestora_operaciones.csv": ("utf-8", r"^(\d\d/\d\d/\d{4});", "%d/%m/%Y"),
    # the broker file is an HTML table saved as .xls with one row per line
    "operaciones_broker.xls": ("utf-8", r"^<tr><td>(\d{4}-\d\d-\d\d)</td>", "%Y-%m-%d"),
}


def csv_window(demo_dir: Path, name: str, start_on: date | None, end_before: date | None) -> bytes:
    """The demo CSV with only the data rows dated in ``[start_on, end_before)``.

    Header, metadata and footer lines stay as they are, like a statement downloaded for a
    period. The bytes keep the original encoding.
    """
    encoding, pattern, fmt = _DATED[name]
    text = (demo_dir / name).read_bytes().decode(encoding)
    rx = re.compile(pattern)
    out: list[str] = []
    for line in text.splitlines():
        found = rx.match(line)
        if found:
            day = datetime.strptime(found.group(1), fmt).date()  # noqa: DTZ007
            if (start_on and day < start_on) or (end_before and day >= end_before):
                continue
        out.append(line)
    return ("\n".join(out) + "\n").encode(encoding)


def install_demo_profiles(dep: Deployment, skip: set[str]) -> dict[str, int]:
    """Install and verify the demo profiles directly in the database (a deliberate shortcut).

    The journeys drive the whole path of a profile through the screens only for two of them: one
    YAML file imported and verified with a trial file, and one added from the community catalog.
    The other eleven would repeat the same clicks a dozen times without testing anything new, so
    they are written here already verified, which is the state the interface leaves them in.
    What matters is that every demo file is then imported through the real import screens with
    these profiles. Returns name -> profile id.
    """
    from app.db import models as m
    from app.imports.profile import ImportProfile

    repo = Path(__file__).resolve().parents[2]
    ids: dict[str, int] = {}
    with dep.services.factory.begin() as s:
        for path in sorted((repo / "demo" / "profiles").glob("*.yaml")):
            if path.name in skip:
                continue
            profile = ImportProfile.from_yaml(path.read_text("utf-8"))
            row = m.ImportProfile(
                name=profile.name,
                kind=m.ProfileKind(profile.kind),
                schema_version=1,
                yaml=profile.to_yaml(),
                sha256=profile.sha256(),
                status=m.ProfileStatus.VERIFIED,
            )
            s.add(row)
            s.flush()
            ids[path.name] = row.id
    return ids


def catalog_tree(root: Path) -> str:
    """An invented community catalog with one profile; returns its ``ref``."""
    from tests.imports.catalog_fixtures import write_a

    ref = "es/bank-a/ledger"
    write_a(root, ref)
    return ref


def first_movement_dates(dep: Deployment) -> dict[int, date]:
    """Instrument id -> date of its first movement (what the price download starts from)."""
    from sqlalchemy import func, select

    from app.db import models as m

    with dep.services.factory() as s:
        stmt = (
            select(m.Movement.instrument_id, func.min(m.Movement.trade_date))
            .where(m.Movement.instrument_id.is_not(None))
            .group_by(m.Movement.instrument_id)
        )
        return {int(i): d for i, d in s.execute(stmt)}
