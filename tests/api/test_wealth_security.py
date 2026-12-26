"""SPEC 13 row 8c, criteria 13, 15 and 17 over HTTP, plus the W_TRANSFER_GROUP_INVALID notice.
Invented names and amounts only."""

from __future__ import annotations

import csv
import io
import logging
import zipfile
from collections import defaultdict
from collections.abc import Iterator
from decimal import Decimal
from typing import Any
from urllib.parse import quote

import pytest
from defusedxml.ElementTree import fromstring
from sqlalchemy import select

from app.api import summary as summary_module
from app.auth.modes import Mode
from app.core.calc.cashflow import add_months
from app.db import models as m
from app.mqtt.payloads import alert_attributes, discovery_config, state_value
from app.mqtt.sensors import SENSORS, load_config
from app.mqtt.snapshot import build_snapshot
from tests.api.conftest import Harness, build_harness
from tests.api.test_wealth_routes import get, page, post

EVIL = "<script>alert(1)</script>"
SENTINEL_ASSET = "SENTINELZQX asset"
SENTINEL_LOAN = "SENTINELZQX loan"
SENTINEL_SERIES = "SENTINELZQX series"
AMOUNTS = ("7777777", "3333333", "987654")


@pytest.fixture
def h(tmp_path: Any) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.INGRESS)
    yield harness
    harness.services.engine.dispose()


def _book(h: Harness, asset_name: str, loan_name: str, series_name: str) -> dict[str, int]:
    first = add_months(h.services.today().replace(day=1), -18)
    series = post(
        h, "/indices", {"name": series_name, "code": "own-1", "frequency": "monthly"}, status=201
    )["id"]
    post(h, f"/indices/{series}/points", {"date": str(first), "value": "987654"})
    asset = post(
        h,
        "/assets",
        {
            "name": asset_name,
            "asset_class": "real_estate",
            "subtype": "home",
            "currency": "EUR",
            "acquired_on": str(first),
            "acquisition_price": "7777777",
            "model": "index",
            "series_id": series,
            "holders": [],
        },
        status=201,
    )["id"]
    loan = post(
        h,
        "/loans",
        {
            "name": loan_name,
            "purpose": "mortgage",
            "currency": "EUR",
            "principal": "3333333",
            "signed_on": str(add_months(first, -1)),
            "first_payment_on": str(first),
            "n_payments": 120,
            "frequency": "monthly",
            "system": "french",
            "rate_type": "fixed",
            "initial_rate_pct": "3",
            "holders": [],
        },
        status=201,
    )["id"]
    post(h, f"/loans/{loan}/assets", {"assets": [{"asset_id": asset}]})
    return {"asset": asset, "loan": loan, "series": series}


def _export(h: Harness, loan: int, fmt: str) -> bytes:
    response = h.call("viewer", "GET", f"/loans/{loan}/schedule/export?format={fmt}")
    assert response.status_code == 200, response.text
    return bytes(response.content)


@pytest.mark.parametrize("prefix", ["=", "+", "-", "@", "\t", "\r", "\n"])
def test_schedule_export(h: Harness, prefix: str) -> None:
    loan = _book(h, "Invented home", "Invented loan", "Invented series")["loan"]
    name = f"{prefix}cmd"
    with h.services.factory.begin() as session:  # control characters cannot enter over HTTP
        row = session.get(m.Loan, loan)
        assert row is not None
        row.name = name

    content = _export(h, loan, "csv")
    rows = list(csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), delimiter=";"))
    header = rows[0]
    assert header[0] in ("Préstamo", "Loan")
    assert len(header) == 9
    gap = next(i for i, row in enumerate(rows) if not any(row))
    plan, totals = rows[1:gap], rows[gap + 2 :]
    assert len(plan) == 120
    assert {row[0] for row in plan + totals} == {f"'{name}"}

    # the totals per year are the figures of the screen
    years = get(h, f"/loans/{loan}")["years"]
    assert len(totals) == len(years)
    for row, year in zip(totals, years, strict=True):
        assert int(row[1]) == year["year"]
        for cell, key in ((3, "interest"), (4, "principal")):
            assert Decimal(row[cell].replace(",", ".")) == Decimal(str(year[key]))
    by_year: dict[str, Decimal] = defaultdict(Decimal)
    for row in plan:
        by_year[row[2][-4:]] += Decimal(row[5].replace(",", "."))  # dd/mm/yyyy in Spanish
    assert [by_year[str(y["year"])] for y in years] == [Decimal(str(y["interest"])) for y in years]

    data = _export(h, loan, "xlsx")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        assert not [n for n in archive.namelist() if "externalLink" in n]
        for part in archive.namelist():
            if part.endswith(".rels"):
                assert b'TargetMode="External"' not in archive.read(part)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("xl/worksheets/sheet1.xml")
    assert b"<f" not in xml
    main = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    first = fromstring(xml).findall(f".//{main}row")[1].findall(f"{main}c")
    assert "".join(first[0].itertext()).startswith("'")
    assert [c.get("t") for c in first[3:8]] == [None] * 5  # numbers, not strings

    with h.services.factory() as session:
        entries = session.scalars(
            select(m.AuditLog.detail).where(m.AuditLog.action == "loan.schedule_export")
        ).all()
    assert len(entries) == 2
    for detail in entries:
        assert "cmd" not in (detail or "")
        assert "3333333" not in (detail or "")


def test_nothing_private_reaches_logs_or_mqtt(
    h: Harness, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    caplog.set_level(logging.DEBUG)
    ids = _book(h, SENTINEL_ASSET, SENTINEL_LOAN, SENTINEL_SERIES)
    get(h, f"/assets/{ids['asset']}")
    get(h, f"/loans/{ids['loan']}")
    get(h, "/networth")
    _export(h, ids["loan"], "csv")
    post(h, "/indices/search", {"source": "ine", "q": "SENTINELZQX"}, status=400)
    post(h, f"/assets/{ids['asset']}/sell", {"sold_on": "1900-01-01"}, status=400)
    post(h, "/loans", {"name": SENTINEL_LOAN, "principal": "7777777"}, status=400)

    snapshot = build_snapshot(h.services.factory, today=h.services.today)
    assert snapshot.loans_outstanding > 0
    with h.services.factory() as session:
        config = load_config(session)
    published = b"".join(
        [state_value(s.key, snapshot, config).encode() for s in SENSORS]
        + [discovery_config("id", s.key, config, snapshot, {}) for s in SENSORS]
        + [alert_attributes(snapshot, config)]
    )
    assert b"SENTINELZQX" not in published
    out = capsys.readouterr()
    logged = out.out + out.err + caplog.text
    for secret in ("SENTINELZQX", *AMOUNTS):
        assert secret not in logged


def test_script_names_render_as_text_everywhere(h: Harness) -> None:
    ids = _book(h, EVIL, EVIL + " loan", EVIL + " series")
    asset, loan, series = ids["asset"], ids["loan"], ids["series"]
    pages = [
        "/assets",
        f"/assets/{asset}",
        "/loans",
        f"/loans/{loan}",
        "/loans/links",
        "/indices",
        f"/indices/{series}",
        "/networth",
        "/",
    ]
    for path in pages:
        assert EVIL not in page(h, path), path
    assert "&lt;script&gt;" in page(h, f"/loans/{loan}")
    for path in (
        f"/assets/{asset}/series.json",
        f"/loans/{loan}/schedule.json",
        "/charts/networth/series.json",
    ):
        response = h.call("admin", "GET", quote(path))
        assert response.status_code == 200, path
        assert response.headers["content-type"].startswith("application/json")
        assert response.headers["x-content-type-options"] == "nosniff"
    text = _export(h, loan, "csv").decode("utf-8-sig")
    assert EVIL in text  # data in a CSV is not markup; the response is never rendered
    response = h.call("viewer", "GET", f"/loans/{loan}/schedule/export?format=csv")
    assert response.headers["content-disposition"].startswith("attachment")


def test_invalid_transfer_group_is_shown(h: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        summary_module, "_invalid_groups", lambda ledger, calc: [{"movement_ids": [41, 42]}]
    )
    h.services.summary.invalidate()
    assert get(h, "/")["warnings"]["invalid_transfer_groups"] == [{"movement_ids": [41, 42]}]
    assert "(#41, #42)" in page(h, "/")
