"""Exports of the lists in CSV, XLSX and ODS (0.1.0.dev15). Invented data only."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from defusedxml import ElementTree
from sqlalchemy import select

from app.auth.modes import Mode
from app.db import models as m
from app.db.models import MovementOrigin
from app.db.models import MovementType as T
from app.reports.export import ReportTable, export_table
from tests.api.conftest import Harness, build_harness

TODAY = datetime.now(UTC).date()


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    with harness.services.factory.begin() as s:
        bank = m.Institution(name="Invented Bank")
        s.add(bank)
        s.flush()
        funds = m.Account(institution_id=bank.id, name="Invented funds",
                          type=m.AccountType.FUND_ACCOUNT, currency="EUR", cash_tracking=False,
                          counts_as_liquidity=False)  # fmt: skip
        savings = m.Account(institution_id=bank.id, name="Invented savings",
                            type=m.AccountType.SAVINGS, currency="EUR", cash_tracking=True,
                            counts_as_liquidity=True)  # fmt: skip
        fund = m.Instrument(other_code="QZ-X", name="Invented fund", kind="fund",
                            asset_class="equity", currency="EUR")  # fmt: skip
        s.add_all([funds, savings, fund])
        s.flush()
        s.add(m.Movement(account_id=funds.id, instrument_id=fund.id, type=T.BUY,
                         trade_date=TODAY - timedelta(days=40), units=Decimal(10),
                         amount=Decimal("-1000"), currency="EUR", origin=MovementOrigin.MANUAL))  # fmt: skip
        s.add(m.Price(instrument_id=fund.id, on_date=TODAY - timedelta(days=1),
                      price=Decimal(120), currency="EUR", source="manual"))  # fmt: skip
        for i, memo in enumerate(("=HYPERLINK(1)", "Invented shop", "+cmd", "@SUM(A1)")):
            s.add(m.Movement(account_id=savings.id, type=T.WITHDRAWAL,
                             trade_date=TODAY - timedelta(days=i), amount=Decimal("-12.50") - i,
                             currency="EUR", origin=MovementOrigin.MANUAL, description=memo))  # fmt: skip
    yield harness
    harness.services.engine.dispose()


def download(h: Harness, path: str, who: str = "admin") -> bytes:
    answer = h.call(who, "GET", path)
    assert answer.status_code == 200, (path, answer.text[:200])
    assert "attachment" in answer.headers["content-disposition"]
    return bytes(answer.content)


def test_the_movements_export_has_every_filtered_row_and_no_formula(h: Harness) -> None:
    text = download(h, "/movements/export?format=csv").decode("utf-8-sig")
    lines = text.strip().splitlines()
    assert len(lines) == 1 + 5  # every movement, not a page
    assert ";" in lines[0]  # a spreadsheet in Spanish
    assert '"\'=HYPERLINK(1)"' in text and '"\'+cmd"' in text and '"\'@SUM(A1)"' in text
    assert '"-12,50"' in text
    assert TODAY.strftime("%d/%m/%Y") in text
    filtered = download(h, "/movements/export?format=csv&search=shop").decode("utf-8-sig")
    assert len(filtered.strip().splitlines()) == 2


def test_the_xlsx_and_ods_have_dates_and_numbers(h: Harness) -> None:
    with zipfile.ZipFile(io.BytesIO(download(h, "/movements/export?format=xlsx"))) as archive:
        sheet = archive.read("xl/worksheets/sheet1.xml").decode()
        assert 'numFmtId="14"' in archive.read("xl/styles.xml").decode()
    serial = (TODAY - date(1899, 12, 30)).days
    assert f'<c r="A2" s="1"><v>{serial}</v></c>' in sheet
    assert "<v>-12.50</v>" in sheet
    with zipfile.ZipFile(io.BytesIO(download(h, "/movements/export?format=ods"))) as archive:
        assert archive.namelist()[0] == "mimetype"
        assert archive.getinfo("mimetype").compress_type == zipfile.ZIP_STORED
        root = ElementTree.fromstring(archive.read("content.xml"))
    office = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"
    kinds = {c.get(f"{office}value-type") for c in root.iter() if c.get(f"{office}value-type")}
    assert kinds == {"string", "float", "date"}


def test_the_other_lists_export(h: Harness) -> None:
    text = download(h, "/instruments/export?format=csv").decode("utf-8-sig")
    assert "Invented fund" in text
    assert '"Total";"";"";"";"";"";"";"1000,00";"1200,00";"200,00"' in text
    for path in ("/deposits/export?format=ods", "/interest/export?format=ods"):
        assert download(h, path)[:2] == b"PK"
    with h.services.factory() as s:
        rows = list(s.scalars(select(m.AuditLog).where(m.AuditLog.action == "list.export")))
    assert len(rows) == 2
    assert all("Invented" not in (r.detail or "") for r in rows)


def test_a_guest_cannot_export(h: Harness) -> None:
    for path in ("/movements/export", "/instruments/export", "/deposits/export"):
        assert h.call("guest", "GET", path).status_code in (403, 404)


def test_the_english_csv_keeps_commas_and_points() -> None:
    table = ReportTable(["A", "B", "C"], [["-x", Decimal("-1.5"), date(2026, 1, 2)]])
    content, _media = export_table("t", table, "csv", locale="en")
    assert content.decode("utf-8-sig").splitlines()[1] == '"\'-x",-1.5,"2026-01-02"'
