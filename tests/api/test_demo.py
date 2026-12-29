"""The HTTP layer on the whole demo: real data through every GET route, the guest sentinel check
(criterion 2b) and the speed of the summary (criterion 7)."""

from __future__ import annotations

import re
import statistics
import time
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.api.routing import ROUTES
from app.auth.modes import Mode
from app.db import models as m
from tests.api.conftest import Harness, build_harness
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures

TODAY = date(2026, 1, 15)
JSON = {"Accept": "application/json"}


@pytest.fixture(scope="module", params=[Mode.INGRESS, Mode.STANDALONE], ids=["ha", "sa"])
def demo(
    request: pytest.FixtureRequest,
    baseline: Any,  # noqa: F811
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Harness]:
    h = build_harness(
        tmp_path_factory.mktemp("demo-api") / "data",
        request.param,
        db_source=baseline.root / "caudal.db",
        app_options={"today": lambda: TODAY},
    )
    yield h
    h.services.engine.dispose()


def _ids(h: Harness) -> dict[str, int]:
    with h.services.factory() as s:

        def first(model: Any, *where: Any) -> int:
            return int(s.scalar(select(model.id).where(*where).order_by(model.id).limit(1)) or 1)

        return {
            "account": first(m.Account),
            "institution": first(m.Institution),
            "holder": first(m.Holder),
            "instrument": first(m.Instrument),
            "movement": first(m.Movement),
            "batch": first(m.ImportBatch),
            "snapshot": first(m.PositionSnapshot),
            "profile": first(m.ImportProfile),
            "planned": 1,
            "user": 1,
        }


def _fill(path: str, ids: dict[str, int]) -> str:
    base = {
        "month": "2025-06",
        "public_id": "0" * 32,
        "provider_id": "yahoo",
        "job_id": "abcdef0123456789",
        "scope_kind": "account",
        "report": "result",
    }

    def one(match: re.Match[str]) -> str:
        name = match.group(1).partition(":")[0]
        if name in base:
            return base[name]
        if name == "ref":
            return str(ids["account"])
        if name == "snapshot_id":
            return str(ids["snapshot"])
        if name == "batch_id":
            return str(ids["batch"])
        if name == "instrument_id":
            return str(ids["instrument"])
        if name == "movement_id":
            return str(ids["movement"])
        if name == "id":
            for key in ("accounts", "institutions", "holders", "instruments", "movements"):
                if path.startswith(f"/{key}"):
                    return str(ids[key[:-1]])
            if path.startswith("/profiles"):
                return str(ids["profile"])
            if path.startswith("/planned"):
                return "1"
        return "1"

    return re.sub(r"\{([^}]+)\}", one, path)


# Page routes that need a precondition or are exercised by their own tests.
SKIP_GET = {"/healthz", "/setup", "/login", "/reauth", "/me/password", "/export"}
# The 308 of the phase 8a moves: the client would follow them out of the Ingress prefix.
SKIP_GET |= {"/planned-expenses", "/planned-expenses/{id:int}", "/liquidity"}
# The 303 to the links does the same (followed in test_budget_routes.py).
SKIP_GET |= {"/forecast/actual"}
# The file of a copy that has to be made first (tests/backup/test_routes.py).
SKIP_GET |= {"/backup/download"}


def test_every_get_route_answers_on_the_demo_as_admin(demo: Harness) -> None:
    ids = _ids(demo)
    own = demo.call("admin", "POST", "/portfolios", headers=JSON, json_body={"name": "Invented"})
    assert own.json()["id"] == 1, own.text
    trip = {
        "name": "Invented",
        "month": f"{demo.services.today():%Y-%m}",
        "amount": "1",
        "movements": [],
    }
    own = demo.call("admin", "POST", "/budget/one-offs", headers=JSON, json_body=trip)
    assert own.json()["id"] == 1, own.text
    failures: list[tuple[str, int, str]] = []
    for d in ROUTES:
        if d.method != "GET" or not d.exists_in(demo.mode) or d.path in SKIP_GET:
            continue
        path = _fill(d.path, ids)
        r = demo.call("admin", "GET", path, headers=JSON)
        if r.status_code >= 400:
            failures.append((path, r.status_code, r.text[:120]))
    # 404 is legitimate only where the demo has no such object (planned expense 1, user 1)
    # The rows of the grid exist only for a preview; the demo's batches are all confirmed.
    failures = [f for f in failures if not (f[1] == 409 and f[0].endswith("/grid.json"))]
    bad = [f for f in failures if f[1] >= 500 or (f[1] != 404 and f[1] != 400)]
    assert not bad, bad
    # The demo has no assets, loans or index series (their routes: test_wealth_routes.py).
    none_yet = ("E_ASSET_NOT_FOUND", "E_LOAN_NOT_FOUND", "E_SERIES_NOT_FOUND")
    missing = [f for f in failures if f[1] == 404 and not any(c in f[2] for c in none_yet)]
    assert len(missing) <= 5, failures


def test_viewer_reads_descriptions_and_counterparties(demo: Harness) -> None:
    r = demo.call("viewer", "GET", "/movements", headers=JSON)
    assert r.status_code == 200
    rows = r.json()["items"]
    assert rows
    assert any(x["description"] or x["counterparty"] for x in rows)


def _sentinels(h: Harness) -> list[str]:
    with h.services.factory() as s:
        out: set[str] = set()
        for model, col in (
            (m.Account, "name"),
            (m.Institution, "name"),
            (m.Holder, "display_name"),
            (m.Instrument, "name"),
        ):
            out.update(getattr(r, col) for r in s.scalars(select(model)))
        out.update(r.isin for r in s.scalars(select(m.Instrument)) if r.isin is not None)
        out.update(
            d for (d,) in s.execute(select(m.Movement.description).limit(200)) if d and len(d) > 5
        )
    summary = h.services.summary.summary(
        __import__("app.core.types", fromlist=["SYSTEM_ACTOR"]).SYSTEM_ACTOR
    )
    out.add(format(summary["net_worth"], "f"))
    return sorted(o for o in out if len(o) >= 4)


def test_guest_never_sees_a_demo_value(demo: Harness) -> None:
    sentinels = _sentinels(demo)
    assert len(sentinels) > 10
    ids = _ids(demo)
    seen = 0
    for d in ROUTES:
        if not d.exists_in(demo.mode) or d.path in SKIP_GET or d.path == "/logout":
            continue
        path = _fill(d.path, ids)
        for accept in ("application/json", "text/html"):
            r = demo.call(
                "guest",
                d.method,
                path,
                headers={"Accept": accept, "HX-Request": "true"},
                json_body={} if d.method != "GET" else None,
            )
            seen += 1
            body = r.text
            for value in sentinels:
                assert value not in body, (d.method, path, value)
    assert seen > 100
    home = demo.call("guest", "GET", "/", headers={"Accept": "text/html"})
    assert home.status_code == 200
    for value in sentinels:
        assert value not in home.text
    # no amounts, counts or dates of activity on the guest home either
    assert not re.search(r"\d{4}-\d{2}-\d{2}", home.text)


def test_summary_is_under_one_second_when_warm(demo: Harness) -> None:
    demo.call("admin", "GET", "/", headers=JSON)  # warm the cache
    times = []
    for _ in range(20):
        start = time.perf_counter()
        r = demo.call("viewer", "GET", "/", headers=JSON)
        times.append(time.perf_counter() - start)
        assert r.status_code == 200
    p95 = sorted(times)[18]
    assert p95 < 1.0, (p95, statistics.mean(times))
    body = r.json()
    assert body["net_worth"] and body["allocation"]["asset_class"]


def test_cold_summary_is_reasonable(demo: Harness, tmp_path: Path) -> None:
    demo.services.summary.invalidate()
    start = time.perf_counter()
    r = demo.call("viewer", "GET", "/", headers=JSON)
    assert r.status_code == 200
    assert time.perf_counter() - start < 30  # not a criterion: a guard against a runaway


# ----------------------------------------------------------------------------- import flow


def _profile_id(h: Harness, contains: str) -> int:
    with h.services.factory() as s:
        for p in s.scalars(select(m.ImportProfile)):
            if contains in p.name:
                return p.id
    raise AssertionError(contains)


def test_upload_preview_resolve_confirm_and_discard(demo: Harness, baseline: Any) -> None:  # noqa: F811
    out = baseline.world.out
    pid = _profile_id(demo, "cuenta corriente")
    data = (out / "banco_cuenta_corriente.csv").read_bytes()
    r = demo.call(
        "admin", "POST", "/import/upload", data={"profile_id": str(pid)},
        files={"file": ("x.csv", data, "text/csv")}, headers=JSON,
    )  # fmt: skip
    assert r.status_code == 200, r.text
    preview = r.json()
    batch = preview["batch_id"]
    assert preview["counts"]["duplicate"] > 0  # the demo already holds these rows
    assert "category_totals" in preview
    # no profile given: the proposals whose `match` fits the file
    prop = demo.call(
        "admin", "POST", "/import/upload", files={"file": ("x.csv", data, "text/csv")}, headers=JSON
    )
    assert prop.status_code == 200 and prop.json()["proposals"]
    got = demo.call("admin", "GET", f"/import/{batch}?rows_offset=0", headers=JSON)
    assert got.status_code == 200 and "rows" in got.json()
    res = demo.call(
        "admin",
        "POST",
        f"/import/{batch}/resolve",
        json_body={"acknowledge_dedupe": True},
        headers=JSON,
    )
    assert res.status_code == 200, res.text
    assert demo.call("viewer", "GET", f"/import/{batch}", headers=JSON).status_code == 403
    bad = demo.call(
        "admin", "POST", f"/import/{batch}/resolve", json_body={"accounts": 1}, headers=JSON
    )
    assert bad.status_code == 400
    assert (
        demo.call(
            "admin", "POST", f"/import/{batch}/discard", json_body={}, headers=JSON
        ).status_code
        == 200
    )
    again = demo.call("admin", "POST", f"/import/{batch}/discard", json_body={}, headers=JSON)
    assert again.status_code == 409  # E_BATCH_STATE
    assert demo.call("admin", "GET", "/import/999999", headers=JSON).status_code == 404
    junk = demo.call(
        "admin", "POST", "/import/upload", data={"profile_id": str(pid)},
        files={"file": ("x.csv", b"PK\x03\x04 not what it says", "text/csv")}, headers=JSON,
    )  # fmt: skip
    assert junk.status_code in (400, 415, 422), junk.text


def test_prices_csv_upload_and_confirm(demo: Harness, baseline: Any) -> None:  # noqa: F811
    out = baseline.world.out
    path = out / "precios_diarios.csv"
    if not path.exists():
        pytest.skip("no fixed-format price file in this demo")
    r = demo.call(
        "admin",
        "POST",
        "/prices/upload",
        files={"file": ("p.csv", path.read_bytes(), "text/csv")},
        headers=JSON,
    )
    assert r.status_code == 200, r.text
    batch = r.json()["batch_id"]
    confirmed = demo.call("admin", "POST", f"/import/{batch}/confirm", json_body={}, headers=JSON)
    assert confirmed.status_code == 200, confirmed.text
    assert (
        demo.call(
            "admin", "POST", f"/import/{batch}/rollback", json_body={}, headers=JSON
        ).status_code
        == 200
    )


def test_pp_upload_is_rejected_cleanly_for_a_non_pp_file(demo: Harness) -> None:
    r = demo.call(
        "admin", "POST", "/import/pp/upload",
        files={"file": ("pp.xml", b"<?xml version='1.0'?><a/>", "text/xml")}, headers=JSON,
    )  # fmt: skip
    assert r.status_code in (400, 415, 422)
    assert r.json()["error"].startswith("E_")
    # XXE / entity expansion are the reader's job (phase 3); the route only maps the code
    bomb = b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><a>&x;</a>'
    r2 = demo.call(
        "admin",
        "POST",
        "/import/pp/upload",
        files={"file": ("pp.xml", bomb, "text/xml")},
        headers=JSON,
    )
    assert r2.status_code in (400, 415, 422)
    assert "root:" not in r2.text


def test_pp_upload_preview_and_discard(demo: Harness, baseline: Any) -> None:  # noqa: F811
    xml = baseline.world.out / "pp" / "demo-portfolio.xml"
    if not xml.exists():
        pytest.skip("no Portfolio Performance file in this demo")
    r = demo.call(
        "admin",
        "POST",
        "/import/pp/upload",
        files={"file": ("pp.xml", xml.read_bytes(), "text/xml")},
        headers=JSON,
    )
    assert r.status_code == 200, r.text
    batch = r.json()["batch_id"]
    assert r.json()["accounts"]
    assert (
        demo.call(
            "admin", "POST", f"/import/{batch}/discard", json_body={}, headers=JSON
        ).status_code
        == 200
    )
    leftovers = list(demo.services.paths.tmp.iterdir())
    assert leftovers == []  # /data/tmp is empty after the import, also after an error
