"""SPEC 13 row 8a: criterion 12 (formula prefixes in every export) and criterion 16 (nothing
personal of the new routes reaches the logs, `audit_log` or MQTT). Invented data only."""

from __future__ import annotations

import csv
import io
import json
import logging
import zipfile
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select

from app.core.calc.cashflow import add_months, month_start
from app.core.types import MovementType
from app.db import models as m
from app.imports.readers.xlsx import XlsxReader
from app.imports.types import FileOptions, Limits
from app.mqtt.snapshot import build_snapshot
from tests.api.conftest import Harness
from tests.mqtt.test_sensors import ALL_KEYS, publish

JSON = {"Accept": "application/json"}
TODAY = datetime.now(UTC).date()
THIS = month_start(TODAY)
LAST = add_months(THIS, -1)
REF = f"period=month&ref={LAST:%Y-%m}"
PREFIXES = ("=", "+", "-", "@", "\t", "\r", "\n")


def get(h: Harness, path: str) -> Any:
    r = h.call("admin", "GET", path, headers=JSON)
    assert r.status_code == 200, (path, r.text)
    return r


def post(h: Harness, path: str, body: Any = None) -> Any:
    r = h.call("admin", "POST", path, json_body={} if body is None else body, headers=JSON)
    assert r.status_code in (200, 201), (path, r.text)
    return r


def _book(h: Harness, entries: list[tuple[str | None, str, str, str | None]]) -> int:
    """Movements (category name, counterparty, amount, description) in each of the last four
    months; returns the account id."""
    with h.services.factory.begin() as s:
        inst = m.Institution(name="Bank")
        s.add(inst)
        s.flush()
        account = m.Account(
            institution_id=inst.id, name="Current", type=m.AccountType.CURRENT, currency="EUR",
            cash_tracking=True, counts_as_liquidity=True, track_cashflow=True,
        )  # fmt: skip
        s.add(account)
        s.flush()
        categories: dict[str, int] = {}
        for name, *_rest in entries:
            if name is not None and name not in categories:
                row = m.Category(kind=m.CategoryKindEnum.EXPENSE, name=name)
                s.add(row)
                s.flush()
                categories[name] = row.id
        seq = 0
        for back in range(4, 0, -1):
            for name, party, amount, concept in entries:
                seq += 1
                value = Decimal(amount)
                category = None if name is None else categories[name]
                s.add(
                    m.Movement(
                        account_id=account.id,
                        type=MovementType.CONTRIBUTION if value > 0 else MovementType.WITHDRAWAL,
                        trade_date=add_months(THIS, -back).replace(day=5),
                        seq=seq,
                        amount=value,
                        currency="EUR",
                        origin=m.MovementOrigin.MANUAL,
                        counterparty=party,
                        description=concept,
                        category_id=category,
                        category_source=None if category is None else m.CategorySource.MANUAL,
                    )
                )
        ident = account.id
    h.services.summary.invalidate()
    return ident


def _strings(content: bytes, fmt: str) -> list[list[str]]:
    if fmt == "csv":
        return list(csv.reader(io.StringIO(content.decode("utf-8-sig"), newline=""), delimiter=";"))
    [sheet] = XlsxReader().read(content, FileOptions(), Limits()).sheets
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        assert b"<f" not in z.read("xl/worksheets/sheet1.xml")
    return [[str("" if c is None else c) for c in row] for row in sheet.rows]


@pytest.mark.parametrize("fmt", ["csv", "xlsx"])
def test_every_formula_prefix_is_neutralised(harness: Harness, fmt: str) -> None:
    entries = [(f"{p}Cat{n}", f"{p}Party{n}", str(-(n + 1)), None) for n, p in enumerate(PREFIXES)]
    _book(harness, list(entries))
    for report, column in (("breakdown", 0), ("counterparties", 1)):
        url = f"/reports/export?report={report}&side=expense&format={fmt}&{REF}"
        table = _strings(get(harness, url).content, fmt)
        cells = [c for row in table for c in row]
        for entry in entries:
            text = entry[column]
            assert not any(c == text for c in cells), (report, text)
            # XML readers may hand back a carriage return as a line feed.
            wanted = {"'" + text, "'" + text.replace("\r", "\n")}
            assert wanted & set(cells), (report, text, cells)
        for c in cells:
            assert not c.startswith(PREFIXES) or _is_number(c), (report, c)


def _is_number(text: str) -> bool:
    try:
        Decimal(text)
    except ArithmeticError:
        return False
    return True


SENTINELS = (
    "QZSENTINELPARTY",
    "QZSENTINELCONCEPT",
    "QZSENTINELCATEGORY",
    "QZSENTINELITEM",
    "7777.77",
    "3333.33",
)


def test_new_routes_leak_nothing_to_logs_audit_or_mqtt(
    harness: Harness, caplog: pytest.LogCaptureFixture
) -> None:
    account = _book(
        harness,
        [
            ("QZSENTINELCATEGORY", "QZSENTINELPARTY", "-7777.77", "QZSENTINELCONCEPT one"),
            (None, "QZSENTINELPARTY pay", "3333.33", "QZSENTINELCONCEPT two"),
        ],
    )
    with caplog.at_level(logging.DEBUG):
        item = {
            "direction": "expense",
            "name": "QZSENTINELITEM",
            "amount": "7777.77",
            "currency": "EUR",
            "first_due": LAST.replace(day=5).isoformat(),
            "recurrence": "monthly",
            "account_id": account,
        }
        ident = post(harness, "/forecast/items", item).json()["id"]
        post(harness, f"/forecast/items/{ident}", item)
        with harness.services.factory.begin() as s:
            row = s.get(m.PlannedItem, ident)
            assert row is not None
            row.tracked_from = add_months(THIS, -6)
            row.first_due = add_months(THIS, -4).replace(day=5)
        window = f"from={add_months(THIS, -4).isoformat()}&to={TODAY.isoformat()}"
        links = get(harness, f"/budget/{THIS:%Y-%m}?{window}").json()["links"]
        first = links["rows"][0]
        key = {k: first[k] for k in ("item_id", "due", "movement_id")}
        post(harness, "/forecast/links/apply", {"links": [key]})
        applied = get(harness, f"/budget/{THIS:%Y-%m}?{window}&section=applied").json()["links"]
        post(harness, f"/forecast/links/{applied['rows'][0]['id']}/undo")
        for proposal in get(harness, "/forecast/proposals").json()["proposals"]:
            group = {k: proposal[k] for k in ("direction", "group_kind", "group_key")}
            post(harness, "/forecast/proposals/dismiss", group)
        get(harness, "/forecast/proposals?section=dismissed")
        for path in ("/forecast/scenarios.json", "/forecast/calendar.json", "/forecast/items"):
            get(harness, path)
        ranking = get(harness, f"/reports/counterparties.json?{REF}").json()
        get(harness, ranking["rows"][0]["href"])
        for report in ("breakdown", "compare", "flow", "heatmap", "counterparties"):
            query = f"{REF}&compare=prev" if report == "compare" else REF
            get(harness, f"/reports/{report}.json?{query}")
            get(harness, f"/reports/export?report={report}&format=csv&{REF}")
        for path in ("networth", "savings-rate", "fixed-variable"):
            get(harness, f"/reports/{path}.json")
        post(harness, f"/forecast/items/{ident}/delete")
        transport, _ = publish(harness.services.factory, ALL_KEYS)
        snapshot = build_snapshot(harness.services.factory)
    logged = "\n".join(
        record.getMessage() + " " + repr(record.__dict__) for record in caplog.records
    )
    with harness.services.factory() as s:
        audit = json.dumps(
            [
                {c.name: str(getattr(a, c.name)) for c in m.AuditLog.__table__.columns}
                for a in s.scalars(select(m.AuditLog))
            ]
        )
    mqtt = b"\n".join(x.topic.encode() + b"\0" + x.payload for x in transport.sent).decode()
    mqtt += repr(snapshot)
    with harness.services.factory() as s:
        for table in m.Base.metadata.sorted_tables:
            if table.name != "movement":
                stored = repr([tuple(r) for r in s.execute(select(table))])
                assert "QZSENTINELPARTY" not in stored, table.name
    assert "report.export" in audit
    assert transport.sent
    for sentinel in SENTINELS:
        assert sentinel not in logged, sentinel
        assert sentinel not in audit, sentinel
        assert sentinel not in mqtt, sentinel
