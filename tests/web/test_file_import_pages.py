"""The screens of the Portfolio Performance and price CSV imports, in both modes (invented data):
upload page, preview, confirm, discard, levels and hostile files."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from sqlalchemy import func, select

from app.db import models as m
from tests.api.conftest import Harness
from tests.imports.pp_support import Doc
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures
from tests.web.datafix import JSON, demo, get_html, in_english  # noqa: F401 - fixture
from tests.web.pagecheck import check_page

HEADER = "instrument;date;price;currency\n"
EVIL = "<script>alert(1)</script>"


def _pp_file(tag: str, *, delivery: bool = True) -> bytes:
    """Two accounts, one security with two prices, a deposit, a purchase and a delivery."""
    doc = Doc()
    sec = doc.security(
        f"Fondo inventado {tag}",
        isin=f"QZ00000PP{tag}",
        prices=(("2024-01-02", 1_000_000_000), ("2024-01-03", 1_010_000_000)),
    )
    cash = doc.account(f"Caja {tag} {EVIL}")
    portfolio = doc.portfolio(f"Cartera {tag}", cash)
    doc.cash(cash, "DEPOSIT", "2024-01-01T09:00", 100_000)
    doc.trade(portfolio, cash, sec, "BUY", "2024-01-02T09:00", 50_000, 500_000_000)
    if delivery:
        doc.delivery(portfolio, sec, "DELIVERY_INBOUND", "2024-01-03T09:00", 10_000, 100_000_000)
    return doc.bytes()


def _upload(h: Harness, path: str, data: bytes, name: str = "file.csv") -> Any:
    return h.call("admin", "POST", path, files={"file": (name, data, "text/plain")}, headers=JSON)


def _count(h: Harness, table: Any, batch: int) -> int:
    with h.services.factory() as s:
        found = s.scalar(
            select(func.count()).select_from(table).where(table.import_batch_id == batch)
        )
    return int(found or 0)


def _instrument(h: Harness) -> tuple[str, str]:
    with h.services.factory() as s:
        for i in s.scalars(select(m.Instrument).order_by(m.Instrument.id)):
            if i.isin:
                return i.isin, i.currency
    raise AssertionError("no instrument with ISIN")


@pytest.mark.parametrize("path", ["/import/pp", "/prices/import"])
def test_upload_pages_are_for_admins(demo: Harness, path: str) -> None:  # noqa: F811
    response = get_html(demo, "admin", path)
    check_page(response)
    assert 'type="file"' in response.text and 'data-submit="file-upload"' in response.text
    assert "file_imports.js" in response.text
    for who in ("viewer", "guest"):
        assert get_html(demo, who, path).status_code == 403


@pytest.mark.usefixtures("in_english")
def test_limits_are_stated(demo: Harness) -> None:  # noqa: F811
    assert "50 MiB" in get_html(demo, "admin", "/import/pp").text
    text = get_html(demo, "admin", "/prices/import").text
    assert "20 MiB" in text and "100000" in text and "instrument;date;price;currency" in text


def test_instrument_prices_page_links_the_csv_import(demo: Harness) -> None:  # noqa: F811
    with demo.services.factory() as s:
        iid = s.scalar(select(m.Instrument.id).limit(1))
    assert "/prices/import" in get_html(demo, "admin", f"/prices/{iid}").text
    assert "/prices/import" not in get_html(demo, "viewer", f"/prices/{iid}").text


@pytest.mark.usefixtures("in_english")
def test_price_csv_preview_confirm_and_result(demo: Harness) -> None:  # noqa: F811
    isin, ccy = _instrument(demo)
    rows = f"{isin};2019-03-04;10.5;{ccy}\n{isin};2019-03-05;10.6;{ccy}\n"
    data = (HEADER + rows + f"{isin};2019-03-05;10.6;{ccy}\n").encode()
    uploaded = _upload(demo, "/prices/upload", data)
    assert uploaded.status_code == 200, uploaded.text
    batch = uploaded.json()["batch_id"]

    response = get_html(demo, "admin", f"/import/{batch}")
    check_page(response)
    text = response.text
    assert 'id="price-counts"' in text and isin in text
    assert "Prices: 2 new, 0 replaced, 0 kept." in text
    assert "2019-03-04" in text and "2019-03-05" in text
    assert "Same instrument and date as an earlier row" in text
    assert (
        'data-action="confirm" data-sha="' in text
        and 'aria-describedby="confirm-blocked"' not in text
    )
    for who in ("viewer", "guest"):
        assert get_html(demo, who, f"/import/{batch}").status_code == 403

    sha = text.split('data-sha="')[1].split('"')[0]
    done = demo.call(
        "admin",
        "POST",
        f"/import/{batch}/confirm",
        json_body={"expected_sha256": sha},
        headers=JSON,
    )
    assert done.status_code == 200, done.text
    assert _count(demo, m.Price, batch) == 2
    result = get_html(demo, "admin", f"/import/{batch}")
    check_page(result)
    assert "Prices written" in result.text and "Confirmed" in result.text
    undone = demo.call("admin", "POST", f"/import/{batch}/rollback", json_body={}, headers=JSON)
    assert undone.status_code == 200, undone.text


@pytest.mark.usefixtures("in_english")
def test_price_csv_rejected_rows_and_discard(demo: Harness) -> None:  # noqa: F811
    isin, ccy = _instrument(demo)
    data = (HEADER + f"{isin};2019-04-01;10;{ccy}\n{EVIL};2019-04-01;=1+1;{ccy}\n").encode()
    batch = _upload(demo, "/prices/upload", data, "x<b>.csv").json()["batch_id"]
    response = get_html(demo, "admin", f"/import/{batch}")
    check_page(response)
    assert "E_INSTRUMENT_FORMAT" in response.text and EVIL not in response.text
    assert "=1+1" not in response.text
    assert 'aria-describedby="confirm-blocked"' in response.text
    refused = demo.call("admin", "POST", f"/import/{batch}/confirm", json_body={}, headers=JSON)
    assert refused.json()["error"] == "E_BATCH_HAS_ERRORS"
    gone = demo.call("admin", "POST", f"/import/{batch}/discard", json_body={}, headers=JSON)
    assert gone.status_code == 200
    assert _count(demo, m.Price, batch) == 0


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"", "E_CSV_HEADER"),
        (b"\xff\xfe\x00junk", "E_ENCODING"),
        (b"a,b\n1,2\n", "E_CSV_HEADER"),
        (HEADER.encode() + b'"unclosed', "E_CSV_FORMAT"),
        (b"x" * (20 * 2**20 + 1), "E_FILE_TOO_LARGE"),
    ],
)
def test_hostile_price_files_give_closed_errors(
    demo: Harness,  # noqa: F811
    data: bytes,
    code: str,
) -> None:
    response = _upload(demo, "/prices/upload", data)
    assert response.status_code in (400, 413, 415, 422), response.text
    assert response.json()["error"] == code


@pytest.mark.parametrize(
    "data",
    [
        b"not xml at all",
        b'<?xml version="1.0"?><!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><a>&x;</a>',
        b"PORTFOLIO-encrypted",
    ],
)
def test_hostile_pp_files_give_closed_errors(demo: Harness, data: bytes) -> None:  # noqa: F811
    response = _upload(demo, "/import/pp/upload", data, "x.xml")
    assert response.status_code in (400, 415, 422), response.text
    assert response.json()["error"] == "E_PP_FORMAT"
    assert "root:" not in response.text


@pytest.mark.usefixtures("in_english")
def test_pp_preview_mapping_confirm_and_result(demo: Harness) -> None:  # noqa: F811
    uploaded = _upload(demo, "/import/pp/upload", _pp_file("H01"), "x.xml")
    assert uploaded.status_code == 200, uploaded.text
    body = uploaded.json()
    batch = body["batch_id"]
    response = get_html(demo, "admin", f"/import/{batch}")
    check_page(response)
    text = response.text
    assert EVIL not in text and "&lt;script&gt;" in text
    assert text.count("data-pp-account=") == 2
    assert text.count("data-pp-security=") == 1
    assert text.count("data-pp-delivery=") == 1
    assert '<dt>Accounts to create</dt><dd class="num">2</dd>' in text
    assert '<dt>Prices</dt><dd class="num">2</dd>' in text
    for who in ("viewer", "guest"):
        assert get_html(demo, who, f"/import/{batch}").status_code == 403

    accounts = {
        a["pp_key"]: {
            "new_institution": "Entidad inventada PP",
            "account_type": "brokerage" if a["kind"] == "portfolio" else "current",
            "holders": {},
        }
        for a in body["accounts"]
    }
    security = body["securities"][0]
    confirm = {
        "expected_sha256": text.split('data-sha="')[1].split('"')[0],
        "pp_accounts": accounts,
        "pp_securities": {
            security["pp_key"]: {
                "name": security["name"],
                "isin": security["isin"],
                "currency": "EUR",
                "kind": "fund",
                "asset_class": "equity",
            }
        },
    }
    path = f"/import/{batch}/confirm"
    undecided = demo.call("admin", "POST", path, json_body=confirm, headers=JSON)
    assert undecided.json()["error"] == "E_PP_DELIVERY_UNDECIDED"
    confirm["pp_deliveries"] = [[body["deliveries"][0], "transfer"]]
    done = demo.call("admin", "POST", path, json_body=confirm, headers=JSON)
    assert done.status_code == 200, done.text
    assert _count(demo, m.Movement, batch) == 3
    result = get_html(demo, "admin", f"/import/{batch}")
    check_page(result)
    assert "Movements imported" in result.text

    # the same instrument is now preselected for the next file that names it
    again = _upload(demo, "/import/pp/upload", _pp_file("H01"), "x.xml").json()["batch_id"]
    preview = get_html(demo, "admin", f"/import/{again}").text
    assert 'data-match=""' not in preview and "data-match=" in preview
    assert (
        demo.call("admin", "POST", f"/import/{again}/discard", json_body={}, headers=JSON)
    ).status_code == 200
    undone = demo.call("admin", "POST", f"/import/{batch}/rollback", json_body={}, headers=JSON)
    assert undone.status_code == 200, undone.text


@pytest.mark.usefixtures("in_english")
def test_pp_file_with_errors_cannot_be_confirmed(demo: Harness) -> None:  # noqa: F811
    doc = Doc()
    cash = doc.account("Caja con error")
    doc.cash(cash, "DEPOSIT", "1800-01-01T09:00", 100)
    batch = _upload(demo, "/import/pp/upload", doc.bytes(), "x.xml").json()["batch_id"]
    response = get_html(demo, "admin", f"/import/{batch}")
    check_page(response)
    assert 'id="pp-issues"' in response.text and "E_PP_DATE" in response.text
    assert 'aria-describedby="confirm-blocked"' in response.text
    assert date(1800, 1, 1).isoformat() not in response.text
    demo.call("admin", "POST", f"/import/{batch}/discard", json_body={}, headers=JSON)


HISTORY = '"Date","Price","Open","High","Low","Change %"\n"Mar 13, 2016","10.50","","","",""\n'


@pytest.mark.usefixtures("in_english")
def test_past_prices_from_the_screen_of_the_instrument(demo: Harness) -> None:  # noqa: F811
    with demo.services.factory() as s:
        iid = s.scalar(select(m.Instrument.id).order_by(m.Instrument.id).limit(1))
    page = get_html(demo, "admin", f"/instruments/{iid}")
    check_page(page)
    assert 'data-submit="price-history"' in page.text
    assert "price-history" not in get_html(demo, "viewer", f"/instruments/{iid}").text

    path, data = f"/prices/{iid}/history", HISTORY.encode()
    ref = "us/investing/historical-prices-csv"
    for who in ("viewer", "guest"):
        files = {"file": ("h.csv", data, "text/csv")}
        assert demo.call(who, "POST", path, files=files, headers=JSON).status_code == 403
    found = _upload(demo, path, data).json()
    assert found["verified"] == [] and [o["ref"] for o in found["offered"]] == [ref]
    none = _upload(demo, path, data.replace(b"Price", b"Quote")).json()
    assert none == {"verified": [], "unverified": [], "offered": []}

    added = demo.call(
        "admin",
        "POST",
        "/profiles/catalog/add",
        json_body={"ref": ref, "sha256": found["offered"][0]["sha256"]},
        headers=JSON,
    ).json()
    pid = added["profile_id"]
    assert [p["profile_id"] for p in _upload(demo, path, data).json()["unverified"]] == [pid]
    trial = demo.call(
        "admin",
        "POST",
        "/import/upload",
        data={"profile_id": str(pid), "trial": "true"},
        files={"file": ("h.csv", data, "text/csv")},
        headers=JSON,
    )
    assert trial.status_code == 200, trial.text
    done = demo.call(
        "admin",
        "POST",
        f"/profiles/{pid}/verify",
        json_body={"preview_batch_id": trial.json()["batch_id"]},
        headers=JSON,
    )
    assert done.status_code == 200, done.text

    batch = _upload(demo, path, data).json()["batch_id"]
    shown = get_html(demo, "admin", f"/import/{batch}?rows_offset=0")
    check_page(shown)
    assert "Prices of:" in shown.text and f"/instruments/{iid}" in shown.text
    assert "no day in common" in shown.text
    assert "Prices: 1 new, 0 replaced, 0 kept." in shown.text
    gone = demo.call("admin", "POST", f"/import/{batch}/discard", json_body={}, headers=JSON)
    assert gone.status_code == 200, gone.text
