"""The routes wired to the services: happy paths, error mapping (8.4 bis) and levels (9-8, 9-9)."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from starlette.testclient import TestClient

from app.api.errors import FORBIDDEN_BODY, status_for
from app.auth.modes import Mode
from app.db import models as m
from tests.api.conftest import Harness, build_harness

JSON = {"Accept": "application/json"}


def post(h: Harness, who: str, path: str, body: Any = None, **kw: Any) -> Any:
    return h.call(who, "POST", path, json_body={} if body is None else body, headers=JSON, **kw)


def get(h: Harness, who: str, path: str) -> Any:
    return h.call(who, "GET", path, headers=JSON)


@pytest.fixture
def book(harness: Harness) -> dict[str, int]:
    """An institution, a holder, two accounts and an instrument created through the API."""
    ids: dict[str, int] = {}
    ids["inst"] = post(harness, "admin", "/institutions", {"name": "Banco Inventado"}).json()["id"]
    ids["holder"] = post(harness, "admin", "/holders", {"display_name": "Ana Inventada"}).json()[
        "id"
    ]
    r = post(
        harness, "admin", "/accounts",
        {"institution_id": ids["inst"], "name": "Corriente", "type": "current", "currency": "EUR",
         "holders": [{"holder_id": ids["holder"], "share_pct": "100"}]},
    )  # fmt: skip
    assert r.status_code == 201, r.text
    ids["acc"] = r.json()["id"]
    ids["acc2"] = post(
        harness, "admin", "/accounts",
        {"institution_id": ids["inst"], "name": "Ahorro", "type": "savings", "currency": "EUR"},
    ).json()["id"]  # fmt: skip
    r = post(
        harness, "admin", "/instruments",
        {"isin": "QZ0000000017", "name": "Fondo Inventado", "kind": "fund",
         "asset_class": "equity", "currency": "EUR"},
    )  # fmt: skip
    assert r.status_code == 201, r.text
    ids["ins"] = r.json()["id"]
    return ids


def test_masters_roundtrip_and_validation(harness: Harness, book: dict[str, int]) -> None:
    detail = get(harness, "viewer", f"/accounts/{book['acc']}").json()
    assert detail["name"] == "Corriente" and detail["holders"][0]["share_pct"] == "100.0000"
    listed = get(harness, "viewer", "/accounts").json()["accounts"]
    assert {a["name"] for a in listed} == {"Corriente", "Ahorro"}
    assert post(harness, "admin", "/institutions", {"name": "banco inventado"}).status_code == 409
    assert (
        post(
            harness,
            "admin",
            "/accounts",
            {"institution_id": 9999, "name": "X", "type": "current", "currency": "EUR"},
        ).status_code
        == 404
    )
    bad = post(
        harness,
        "admin",
        "/instruments",
        {
            "isin": "QZ0000000018",
            "name": "X",
            "kind": "fund",
            "asset_class": "equity",
            "currency": "EUR",
        },
    )
    assert bad.status_code == 400  # wrong check digit
    r = post(
        harness,
        "admin",
        "/accounts",
        {
            "institution_id": book["inst"],
            "name": "Mal",
            "type": "current",
            "currency": "EUR",
            "holders": [{"holder_id": book["holder"], "share_pct": "60"}],
        },
    )
    assert r.status_code == 400  # shares must add up to 100
    assert (
        post(harness, "admin", f"/accounts/{book['acc']}", {"name": "Corriente 2"}).status_code
        == 200
    )
    assert post(harness, "admin", f"/accounts/{book['acc2']}/archive", {}).status_code == 200
    assert len(get(harness, "viewer", "/accounts").json()["accounts"]) == 1
    assert (
        post(harness, "admin", f"/instruments/{book['ins']}/watch", {"watch": True}).status_code
        == 200
    )
    assert get(harness, "viewer", f"/instruments/{book['ins']}").json()["watch"] is True
    assert get(harness, "viewer", "/accounts/999999").status_code == 404
    pe = post(
        harness,
        "admin",
        "/forecast/items",
        {
            "direction": "expense",
            "name": "Seguro",
            "amount": "120.50",
            "currency": "EUR",
            "first_due": "2026-03-01",
            "recurrence": "yearly",
        },
    )
    assert pe.status_code == 201
    assert get(harness, "viewer", "/forecast/scenarios.json").status_code == 200
    assert post(harness, "admin", f"/forecast/items/{pe.json()['id']}/delete").status_code == 200


def test_manual_movements_and_categories(harness: Harness, book: dict[str, int]) -> None:
    mv = post(
        harness,
        "admin",
        "/movements",
        {
            "account_id": book["acc"],
            "type": "contribution",
            "trade_date": "2025-05-02",
            "amount": "1500.00",
            "description": "Nomina inventada",
            "counterparty": "Empresa Inventada",
        },
    )
    assert mv.status_code == 201, mv.text
    mid = mv.json()["id"]
    out = post(
        harness,
        "admin",
        "/movements",
        {
            "account_id": book["acc"],
            "type": "withdrawal",
            "trade_date": "2025-05-03",
            "amount": "-40.00",
            "description": "Super inventado",
        },
    )
    assert out.status_code == 201, out.text
    listing = get(harness, "viewer", f"/movements?account_id={book['acc']}").json()
    assert listing["total"] == 2
    assert any(
        r["description"] == "Nomina inventada" for r in listing["items"]
    )  # viewers read texts
    bad = post(
        harness,
        "admin",
        "/movements",
        {
            "account_id": book["acc"],
            "type": "contribution",
            "trade_date": "2025-05-02",
            "amount": "-5",
        },
    )
    assert bad.status_code == 400 and bad.json()["error"].startswith("E_")
    assert get(harness, "viewer", "/movements?type=bogus").status_code == 400
    tree = get(harness, "viewer", "/categories").json()["categories"]
    leaf = next(c for c in tree if c["kind"] == "income")
    r = post(harness, "admin", f"/movements/{mid}/category", {"category_id": leaf["id"]})
    assert r.status_code == 200 and r.json()["changed"] == 1
    assert (
        post(
            harness, "admin", "/movements/category", {"ids": [mid], "category_id": 999999}
        ).status_code
        == 404
    )
    assert (
        post(harness, "admin", "/movements/category", {"ids": list(range(1, 502))}).status_code
        == 400
    )
    assert post(harness, "admin", f"/movements/{mid}/category/release").status_code == 200
    assert (
        get(harness, "viewer", f"/movements?uncategorized=true&account_id={book['acc']}").json()[
            "total"
        ]
        >= 1
    )
    assert (
        post(
            harness,
            "admin",
            f"/movements/{mid}",
            {
                "account_id": book["acc"],
                "type": "contribution",
                "trade_date": "2025-05-02",
                "amount": "1600.00",
            },
        ).status_code
        == 200
    )
    assert post(harness, "admin", f"/movements/{mid}/delete").status_code == 200
    assert post(harness, "admin", f"/movements/{mid}/delete").status_code == 404
    summary = get(harness, "viewer", "/").json()
    assert summary["net_worth"] is not None  # the summary follows the writes (cache invalidated)


def test_cashflow_errors_and_the_projection_text(harness: Harness, book: dict[str, int]) -> None:
    # CashflowParamError -> 400 (criterion 9-9b); other closed codes by 8.4 bis
    for path in ("/cashflow/2025-13", "/cashflow/abcd-ef", "/cashflow/series.json?months=0",
                 "/cashflow/projection.json?r=999", "/cashflow/projection.json?s_window=5",
                 "/cashflow/projection.json?months=1", "/cashflow/projection?r=1e5"):  # fmt: skip
        r = get(harness, "viewer", path)
        assert r.status_code == 400, (path, r.status_code, r.text)
    assert get(harness, "viewer", "/cashflow/2025-06?account_id=99999").status_code == 404
    ok = get(harness, "viewer", "/cashflow/2025-06")
    assert ok.status_code == 200
    # the fixed simulation text, in the user's language, on the page and on the .json
    from app.cashflow.service import SIMULATION_TEXT

    page = harness.call("viewer", "GET", "/cashflow/projection", headers={"Accept": "text/html"})
    data = harness.call("viewer", "GET", "/cashflow/projection.json")
    for locale, text in SIMULATION_TEXT.items():
        harness.services.default_locale = locale
        with harness.services.factory.begin() as s:
            row = s.get(m.Setting, "default_locale")
            if row is None:
                s.add(m.Setting(key="default_locale", value=json.dumps(locale)))
            else:
                row.value = json.dumps(locale)
            for u in s.scalars(select(m.AppUser)):
                u.locale = m.Locale(locale)
        page = harness.call(
            "viewer", "GET", "/cashflow/projection", headers={"Accept": "text/html"}
        )
        data = harness.call("viewer", "GET", "/cashflow/projection.json")
        assert text in page.text.replace("&#39;", "'"), locale
        assert data.json()["simulation_text"] == text
    assert harness.call("viewer", "GET", "/cashflow/series.json").status_code == 200
    assert harness.call("viewer", "GET", "/cashflow/bridge.json").status_code == 200


def test_closed_code_mapping() -> None:
    assert status_for("E_CATEGORY_NOT_FOUND") == 404
    assert status_for("E_MOVEMENT_NOT_FOUND") == 404
    for conflict in (
        "E_BULK_BUSY",
        "E_BULK_STALE",
        "E_CATEGORY_NAME_EXISTS",
        "E_CATEGORY_HAS_RULES",
        "E_PREVIEW_STALE",
    ):
        assert status_for(conflict) == 409
    assert status_for("E_FORBIDDEN") == 403
    for plain in ("E_PROJECTION_RETURN", "E_RULE_FIELD", "E_BATCH_TOO_LARGE_X", "E_UNKNOWN_THING"):
        assert status_for(plain) == 400


def test_categories_rules_and_error_codes(harness: Harness, book: dict[str, int]) -> None:
    created = post(
        harness, "admin", "/categories", {"name": "Mascotas inventadas", "kind": "expense"}
    )
    assert created.status_code == 201, created.text
    cid = created.json()["id"]
    assert (
        post(
            harness, "admin", "/categories", {"name": "mascotas inventadas", "kind": "expense"}
        ).status_code
        == 409
    )
    assert post(harness, "admin", "/categories/999999", {"name": "X"}).status_code == 404
    assert (
        post(
            harness, "admin", f"/categories/{cid}", {"name": "Mascotas 2", "parent_id": None}
        ).status_code
        == 200
    )
    rule = post(
        harness,
        "admin",
        "/categories/rules",
        {"field": "counterparty", "op": "contains", "value": "veterinario", "category_id": cid},
    )
    assert rule.status_code == 201, rule.text
    rid = rule.json()["id"]
    assert (
        post(
            harness,
            "admin",
            "/categories/rules",
            {"field": "counterparty", "op": "contains", "value": "x" * 101, "category_id": cid},
        ).status_code
        == 400
    )
    assert (
        post(
            harness,
            "admin",
            "/categories/rules",
            {"field": "counterparty", "op": "regex", "value": "a", "category_id": cid},
        ).status_code
        == 400
    )
    assert (
        post(harness, "admin", f"/categories/{cid}/archive", {}).status_code == 409
    )  # it has rules
    assert get(harness, "viewer", "/categories/rules").json()["rules"][0]["value"] == "veterinario"
    assert post(harness, "admin", "/categories/rules/reorder", {"ids": [rid]}).status_code == 200
    assert (
        post(harness, "admin", "/categories/rules/reorder", {"ids": [rid, 999]}).status_code == 400
    )
    assert post(harness, "admin", "/categories/rules/from-movement/999999").status_code == 404
    assert post(harness, "admin", f"/categories/rules/{rid}/delete").status_code == 200
    assert post(harness, "admin", f"/categories/rules/{rid}/delete").status_code == 404
    preview = post(
        harness, "admin", "/categories/rules/apply/preview", {"only_uncategorized": True}
    )
    assert preview.status_code == 200 and "fingerprint" in preview.json()
    assert (
        post(
            harness,
            "admin",
            "/categories/rules/apply/preview",
            {"date_from": "2025-02-01", "date_to": "2025-01-01"},
        ).status_code
        == 400
    )


def test_bulk_application_runs_as_one_background_job(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "d", Mode.INGRESS)
    with TestClient(h.app, client=("172.30.32.2", 1), raise_server_exceptions=False):  # lifespan
        cid = post(
            h, "admin", "/categories", {"name": "Cosas inventadas", "kind": "expense"}
        ).json()["id"]
        post(h, "admin", "/institutions", {"name": "B"})
        preview = post(h, "admin", "/categories/rules/apply/preview", {}).json()
        confirm = post(
            h, "admin", "/categories/rules/apply/confirm", {"fingerprint": preview["fingerprint"]}
        )
        assert confirm.status_code == 202
        job = confirm.json()["job_id"]
        status: dict[str, Any] = {}
        import time

        for _ in range(100):
            status = get(h, "admin", f"/categories/rules/apply/status/{job}").json()
            if status["state"] in ("done", "failed"):
                break
            time.sleep(0.05)
        assert status["state"] == "done", status
        assert status["changed"] == 0
        stale = post(h, "admin", "/categories/rules/apply/confirm", {"fingerprint": "0" * 16})
        job2 = stale.json()["job_id"]
        for _ in range(100):
            status = get(h, "admin", f"/categories/rules/apply/status/{job2}").json()
            if status["state"] in ("done", "failed"):
                break
            time.sleep(0.05)
        assert status["state"] == "failed" and status["error"] == "E_BULK_STALE"
        assert get(h, "viewer", f"/categories/rules/apply/status/{job}").status_code == 403
        assert get(h, "admin", "/categories/rules/apply/status/nope").status_code == 404
        with h.services.factory() as s:
            actions = [r.action for r in s.scalars(select(m.AuditLog))]
        assert actions.count("category.bulk_apply") == 1
        _ = cid
    h.services.engine.dispose()


def test_bulk_confirm_is_refused_while_another_job_runs(tmp_path: Path) -> None:
    h = build_harness(tmp_path / "d", Mode.INGRESS)
    from datetime import UTC, datetime

    from app.api.jobs import JobStatus

    h.services.bulk._jobs["x"] = JobStatus("x", "running", datetime.now(UTC))
    r = post(h, "admin", "/categories/rules/apply/confirm", {"fingerprint": "0" * 16})
    assert r.status_code == 409 and r.json()["error"] == "E_BULK_BUSY"
    h.services.engine.dispose()


def test_viewer_and_guest_levels_on_cashflow_and_categories(harness: Harness) -> None:
    for path in ("/cashflow", "/cashflow/2025-06", "/cashflow/series.json", "/cashflow/bridge.json",
                 "/cashflow/projection", "/cashflow/projection.json", "/categories", "/categories/rules"):  # fmt: skip
        assert get(harness, "guest", path).content == FORBIDDEN_BODY, path
        assert get(harness, "viewer", path).status_code == 200, path
    for path in (
        "/movements/1/category",
        "/movements/category",
        "/movements/1/category/release",
        "/movements/category/release",
    ):
        for who in ("guest", "viewer"):
            r = post(harness, who, path, {"ids": [1]})
            assert r.status_code == 403 and r.content == FORBIDDEN_BODY, (who, path)


def test_export_is_complete_safe_and_audited(harness: Harness, book: dict[str, int]) -> None:
    post(harness, "admin", "/institutions", {"name": '=HYPERLINK("http://x")'})
    post(harness, "admin", "/institutions", {"name": "+cmd|calc"})
    post(harness, "admin", "/institutions", {"name": "-5+5"})
    post(harness, "admin", "/institutions", {"name": "@SUM(1)"})
    post(
        harness,
        "admin",
        "/movements",
        {
            "account_id": book["acc"],
            "type": "withdrawal",
            "trade_date": "2025-05-03",
            "amount": "-40.00",
        },
    )
    from app.api.routes import system

    system._last_export[0] = 0.0
    r = harness.call("admin", "POST", "/export/data", json_body={"confirmation": "confirmar"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert r.headers["content-disposition"].startswith('attachment; filename="caudal-export-')
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert "data.json" in z.namelist() and "movement.csv" in z.namelist()
    names = [row["name"] for row in csv.DictReader(io.StringIO(z.read("institution.csv").decode()))]
    assert '\'=HYPERLINK("http://x")' in names and "'+cmd|calc" in names
    assert "'-5+5" in names and "'@SUM(1)" in names
    amounts = [
        row["amount"] for row in csv.DictReader(io.StringIO(z.read("movement.csv").decode()))
    ]
    assert "-40.0000" in amounts  # numbers stay numbers
    blob = b"".join(z.read(n) for n in z.namelist()).decode()
    for forbidden in ("password_hash", "argon2", "token_sha256", "setup_token", "secret.key"):
        assert forbidden not in blob
    again = harness.call("admin", "POST", "/export/data", json_body={"confirmation": "confirmar"})
    assert again.status_code == 429  # rate limited
    with harness.services.factory() as s:
        row = s.scalar(select(m.AuditLog).where(m.AuditLog.action == "export.data"))
        assert row is not None and "Banco" not in (row.detail or "")
    system._last_export[0] = 0.0


def test_wipe_removes_the_financial_data_and_keeps_users_and_audit(
    harness: Harness, book: dict[str, int]
) -> None:
    r = harness.call("admin", "POST", "/settings/wipe", json_body={"confirmation": "confirmar"})
    assert r.status_code == 200, r.text
    assert get(harness, "viewer", "/accounts").json()["accounts"] == []
    assert get(harness, "viewer", "/institutions").json()["institutions"] == []
    with harness.services.factory() as s:
        assert s.scalar(select(m.AuditLog).where(m.AuditLog.action == "data.wipe")) is not None
        assert s.scalar(select(m.Category).limit(1)) is not None
    assert harness.call("admin", "POST", "/settings/wipe", json_body={}).status_code == 403  # typed


def test_settings_and_providers(harness: Harness) -> None:
    r = post(
        harness,
        "admin",
        "/settings",
        {
            "base_currency": "USD",
            "daily_job_time": "21:15",
            "stale_price_days": 7,
            "mqtt_rounding": "10",
            "mqtt_price_move_up_pct": "7.5",
            "mqtt_price_move_down_pct": "0",
        },
    )
    assert r.status_code == 200 and r.json()["updated"]
    stored = get(harness, "admin", "/settings").json()["settings"]
    assert stored["mqtt_price_move_up_pct"] == "7.5" and stored["mqtt_price_move_down_pct"] == "0"
    assert post(harness, "admin", "/settings", {"default_country": "ES"}).status_code == 200
    assert get(harness, "admin", "/settings").json()["settings"]["default_country"] == "ES"
    assert post(harness, "admin", "/settings", {"default_country": ""}).status_code == 200
    assert get(harness, "admin", "/settings").json()["settings"]["default_country"] == ""
    for edge in ("0", "100", "100.00", "0.05"):
        ok_body = {"mqtt_price_move_up_pct": edge}
        assert post(harness, "admin", "/settings", ok_body).status_code == 200, edge
    assert get(harness, "admin", "/settings").json()["settings"]["base_currency"] == "USD"
    for bad in (
        {"base_currency": "usd"},
        {"daily_job_time": "25:00"},
        {"timezone": "Mars/Base"},
        {"projection_savings_window": 5},
        {"mqtt_rounding": "7"},
        {"default_country": "es"},
        {"default_country": "ESP"},
        {"default_country": 1},
        {"mqtt_price_move_up_pct": "100.01"},
        {"mqtt_price_move_down_pct": "101"},
        {"mqtt_price_move_up_pct": "-1"},
        {"mqtt_price_move_down_pct": "5.123"},
        {"mqtt_price_move_up_pct": "abc"},
        {"mqtt_price_move_up_pct": 5},
        {"surprise": 1},
        {"stale_price_days": 0},
    ):
        assert post(harness, "admin", "/settings", bad).status_code == 400, bad
    page = get(harness, "admin", "/settings/providers").json()
    assert {p["id"] for p in page["providers"]} == {"eodhd", "yahoo"}
    assert page["ecb_enabled"] is True
    no_ack = post(harness, "admin", "/settings/providers/yahoo", {"enabled": True})
    assert no_ack.status_code == 400 and no_ack.json()["error"] == "E_PROVIDER_ACK_REQUIRED"
    assert (
        post(
            harness, "admin", "/settings/providers/yahoo", {"enabled": True, "acknowledged": True}
        ).status_code
        == 200
    )
    assert post(harness, "admin", "/settings/providers/nope", {"enabled": True}).status_code == 400
    sentinel = "SENTINEL-KEY-123456"
    ctl = {"confirmation": "confirmar"}
    assert (
        post(harness, "admin", "/settings/providers/ecb/key", {"key": sentinel, **ctl}).status_code
        == 404
    )
    assert (
        post(harness, "admin", "/settings/providers/eodhd/key", {"key": "short", **ctl}).status_code
        == 400
    )
    assert (
        post(
            harness, "admin", "/settings/providers/eodhd/key", {"key": sentinel, **ctl}
        ).status_code
        == 200
    )
    after = get(harness, "admin", "/settings/providers")
    assert sentinel not in after.text
    eodhd = next(p for p in after.json()["providers"] if p["id"] == "eodhd")
    assert eodhd["key_configured"] is True and "key" not in eodhd
    key_file = harness.services.keys.path
    assert oct(key_file.stat().st_mode & 0o777) == "0o600"
    with harness.services.factory() as s:
        blob = " ".join(f"{r.action}{r.detail}" for r in s.scalars(select(m.AuditLog)))
    assert sentinel not in blob and "provider_secret.set" in blob
    assert sentinel not in get(harness, "admin", "/settings").text
    assert post(harness, "admin", "/settings/providers/eodhd/key/delete", ctl).status_code == 200
    assert (
        get(harness, "admin", "/settings/providers").json()["providers"][0]["key_configured"]
        is False
    )
    # a file that cannot be used never closes the page where the key is written again
    key_file.write_text("{not json")
    broken = get(harness, "admin", "/settings/providers")
    assert broken.status_code == 200 and broken.json()["key_error"] == "E_KEYS_INVALID"
    shown = harness.call("admin", "GET", "/settings/providers", headers={"Accept": "text/html"})
    assert shown.status_code == 200 and "no puede usar el fichero de las claves" in shown.text
    key_file.write_text(json.dumps({"keys": {"eodhd": {"key": sentinel, "set_at": "x"}}}))
    broken = get(harness, "admin", "/settings/providers")
    assert broken.status_code == 200 and broken.json()["key_error"] == "E_KEYS_INVALID"
    key_file.unlink()
    key_file.mkdir()
    broken = get(harness, "admin", "/settings/providers")
    assert broken.status_code == 200 and broken.json()["key_error"] == "E_KEYS_INVALID"
    refused = post(harness, "admin", "/settings/providers/eodhd/key", {"key": sentinel, **ctl})
    assert refused.status_code == 400 and refused.json()["error"] == "E_KEYS_SAVE"
    key_file.rmdir()
    again = post(harness, "admin", "/settings/providers/eodhd/key", {"key": sentinel, **ctl})
    assert again.status_code == 200
    assert get(harness, "admin", "/settings/providers").json()["key_error"] is None


def test_prices_manual_series_review_and_offline_refresh(
    harness: Harness, book: dict[str, int]
) -> None:
    ins = book["ins"]
    assert (
        post(
            harness,
            "admin",
            "/prices/manual",
            {"instrument_id": ins, "on": "2025-05-02", "price": "10.5"},
        ).status_code
        == 200
    )
    assert (
        post(
            harness,
            "admin",
            "/prices/manual",
            {"instrument_id": ins, "on": "2025-05-02", "price": "-1"},
        ).status_code
        == 400
    )
    assert (
        post(
            harness,
            "admin",
            "/prices/manual",
            {"instrument_id": 99999, "on": "2025-05-02", "price": "1"},
        ).status_code
        == 404
    )
    series = get(harness, "viewer", f"/prices/{ins}").json()
    assert (
        series["prices"][0]["price"] == "10.50000000" and series["prices"][0]["source"] == "manual"
    )
    assert get(harness, "viewer", "/prices/99999").status_code == 404
    refreshed = post(harness, "admin", "/prices/refresh")
    assert refreshed.status_code == 200, refreshed.text  # offline stub: failures in the report
    again = post(harness, "admin", "/prices/refresh")
    assert again.status_code == 429 and again.json()["error"] == "E_REFRESH_TOO_SOON"
    one = post(harness, "admin", "/prices/refresh", {"instrument_id": ins})
    assert one.status_code == 200, one.text  # its own limit, apart from "all"
    assert "instruments" in one.json()
    assert post(harness, "admin", "/prices/refresh", {"instrument_id": ins}).status_code == 429
    assert post(harness, "admin", "/prices/refresh", {"instrument_id": 99999}).status_code == 404
    assert post(harness, "admin", "/prices/refresh", {"instrument_id": 0}).status_code == 400
    both = post(harness, "admin", "/prices/refresh", {"instrument_id": ins, "history": True})
    assert both.status_code == 400  # the whole history is for every instrument only
    assert post(harness, "viewer", "/prices/refresh", {"history": True}).status_code == 403
    assert post(harness, "viewer", "/prices/refresh", {"instrument_id": ins}).status_code == 403
    assert (
        post(harness, "admin", f"/prices/{ins}/resolve", {"provider": "yahoo"}).status_code == 400
    )  # disabled
    assert post(harness, "admin", "/prices/review/999999/accept", {}).status_code == 404
    assert post(harness, "admin", "/prices/review/999999/reject").status_code == 404
    bad_symbol = post(
        harness, "admin", f"/prices/{ins}/sources", {"provider": "yahoo", "symbol": "bad symbol!"}
    )
    assert bad_symbol.status_code == 400
    assert (
        post(
            harness,
            "admin",
            f"/prices/{ins}/sources/confirm",
            {"provider": "yahoo", "symbol": "ABC"},
        ).json()["error"]
        == "E_SOURCE_NOT_RESOLVED"
    )


def test_profiles_catalog_and_verification_flow(harness: Harness) -> None:
    text = (
        Path(__file__).resolve().parents[2] / "demo" / "profiles" / "cuenta_bancaria_csv.yaml"
    ).read_text("utf-8")
    saved = post(harness, "admin", "/profiles", {"yaml": text})
    assert saved.status_code == 201 and saved.json()["status"] == "unverified"
    pid = saved.json()["id"]
    detail = get(harness, "admin", f"/profiles/{pid}").json()
    assert detail["status"] == "unverified" and "debit_credit" in detail["yaml"]
    assert (
        post(
            harness,
            "admin",
            "/profiles",
            {"yaml": "schema: 1\nname: x\nevil: !!python/object/apply:os.system ['id']"},
        ).status_code
        == 400
    )
    assert post(harness, "admin", "/profiles", {"yaml": "x: &a [*a]"}).status_code == 400
    assert post(
        harness, "admin", f"/profiles/{pid}/verify", {"preview_batch_id": 1}
    ).status_code in (400, 404)
    assert post(harness, "admin", f"/profiles/{pid}/archive", {}).status_code == 200
    assert post(harness, "admin", "/profiles/999999", {"yaml": text}).status_code == 404
    export = harness.call("admin", "POST", f"/profiles/{pid}/export", json_body={})
    assert export.status_code in (200, 409)
    entries = get(harness, "admin", "/profiles/catalog").json()["entries"]
    assert isinstance(entries, list)
    for ref in ("../etc/passwd", "es/x/y/../z", "nope/none/none", "/abs"):
        r = post(harness, "admin", "/profiles/catalog/add", {"ref": ref})
        assert r.status_code == 404, ref
    export_all = harness.call(
        "admin", "POST", "/export/profiles", json_body={"confirmation": "confirmar"}
    )
    assert export_all.status_code in (200, 409)
    assert get(harness, "admin", "/profiles/new?step=2").status_code == 200
    assert get(harness, "admin", "/profiles/new?step=99").status_code == 400


def test_daily_maintenance_is_scheduled_and_runs_offline(tmp_path: Path) -> None:
    import asyncio

    from app.api.jobs import DAILY_ID

    h = build_harness(tmp_path / "d", Mode.INGRESS)
    calls: list[str] = []
    h.services.change_hooks.append(lambda: calls.append("changed"))
    with TestClient(h.app, client=("172.30.32.2", 1), raise_server_exceptions=False):
        assert h.services.scheduler.get_job(DAILY_ID) is not None
        assert h.services.scheduler.running
    assert not h.services.scheduler.running  # stopped with the application
    asyncio.run(h.services.maintenance.run())  # the network is a stub: it never raises
    assert calls == ["changed"]
    h.services.engine.dispose()


def test_institutions_list_returns_the_default_country(harness: Harness) -> None:
    assert get(harness, "admin", "/institutions").json()["default_country"] == ""
    assert post(harness, "admin", "/settings", {"default_country": "PT"}).status_code == 200
    assert get(harness, "admin", "/institutions").json()["default_country"] == "PT"
    assert get(harness, "viewer", "/institutions").json()["default_country"] == "PT"
