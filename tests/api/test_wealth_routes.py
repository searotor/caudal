"""Assets, indices, loans, loan links and net worth over HTTP (SPEC 9, phase 8c). Invented data."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from app.auth.modes import Mode
from app.core.calc.cashflow import add_months
from app.db import models as m
from tests.api.conftest import Harness, build_harness

JSON = {"Accept": "application/json"}


@pytest.fixture(scope="module")
def h(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Harness]:
    harness = build_harness(tmp_path_factory.mktemp("wealth"), Mode.INGRESS)
    yield harness
    harness.services.engine.dispose()


def post(h: Harness, path: str, body: Any = None, *, who: str = "admin", status: int = 200) -> Any:
    response = h.call(who, "POST", path, json_body=body or {}, headers=dict(JSON))
    assert response.status_code == status, (path, response.status_code, response.text)
    return response.json()


def get(h: Harness, path: str, *, who: str = "admin", status: int = 200) -> Any:
    response = h.call(who, "GET", path, headers=dict(JSON))
    assert response.status_code == status, (path, response.status_code, response.text)
    return response.json()


def page(h: Harness, path: str, *, who: str = "admin", **headers: str) -> str:
    response = h.call(who, "GET", path, headers=headers)
    assert response.status_code == 200, (path, response.status_code, response.text[:400])
    return str(response.text)


@pytest.fixture(scope="module")
def book(h: Harness) -> dict[str, Any]:
    """A holder, a charge account with two loan charges, a home, a car and a mortgage."""
    today = h.services.today()
    first = add_months(today.replace(day=1), -6)
    institution = post(h, "/institutions", {"name": "Invented Bank"}, status=201)["id"]
    holder = post(h, "/holders", {"display_name": "Person One"}, status=201)["id"]
    account = post(
        h,
        "/accounts",
        {"institution_id": institution, "name": "Current", "type": "current", "currency": "EUR"},
        status=201,
    )["id"]
    series = post(
        h, "/indices", {"name": "Own prices", "code": "own-1", "frequency": "monthly"}, status=201
    )["id"]
    for k, value in ((0, "100"), (3, "110")):
        post(h, f"/indices/{series}/points", {"date": str(add_months(first, k)), "value": value})
    home = post(
        h,
        "/assets",
        {
            "name": "Home",
            "asset_class": "real_estate",
            "subtype": "home",
            "currency": "EUR",
            "acquired_on": str(first),
            "acquisition_price": "200000",
            "model": "index",
            "series_id": series,
            "holders": [{"holder_id": holder, "share_pct": "100"}],
        },
        status=201,
    )["id"]
    car = post(
        h,
        "/assets",
        {
            "name": "Car",
            "asset_class": "vehicle",
            "subtype": "car",
            "currency": "EUR",
            "acquired_on": str(first),
            "model": "age_table",
            "table_key": "es_vehicle_age",
            "reference_price": "20000",
            "use_start_on": str(add_months(first, -30)),
            "holders": [],
        },
        status=201,
    )["id"]
    loan = post(
        h,
        "/loans",
        {
            "name": "Mortgage",
            "purpose": "mortgage",
            "currency": "EUR",
            "principal": "100000",
            "signed_on": str(add_months(first, -1)),
            "first_payment_on": str(first),
            "n_payments": 240,
            "frequency": "monthly",
            "system": "french",
            "rate_type": "fixed",
            "initial_rate_pct": "3",
            "charge_account_id": account,
            "holders": [],
        },
        status=201,
    )["id"]
    post(h, f"/loans/{loan}/assets", {"assets": [{"asset_id": home}]})
    movements = [
        post(
            h,
            "/movements",
            {
                "account_id": account,
                "type": "withdrawal",
                "trade_date": str(add_months(first, k)),
                "amount": "-554.60",
                "currency": "EUR",
            },
            status=201,
        )["id"]
        for k in (1, 2)
    ]
    return {
        "first": first,
        "today": today,
        "holder": holder,
        "account": account,
        "series": series,
        "home": home,
        "car": car,
        "loan": loan,
        "movements": movements,
    }


def test_pages_render_for_admin_and_viewer(h: Harness, book: dict[str, Any]) -> None:
    paths = [
        "/assets",
        f"/assets/{book['home']}",
        f"/assets/{book['car']}",
        "/indices",
        f"/indices/{book['series']}",
        "/loans",
        f"/loans/{book['loan']}",
        "/loans/links",
        "/loans/links?section=ambiguous",
        "/networth",
        f"/networth?holder={book['holder']}",
        "/",
        "/forecast",
        "/forecast/calendar",
        "/movements?counted=1",
        "/settings/providers",
    ]
    for path in paths:
        page(h, path)
        if not path.startswith("/settings"):
            page(h, path, who="viewer")
    assert "<html" not in page(h, "/loans/links", **{"HX-Request": "true"})


def test_reading_values(h: Harness, book: dict[str, Any]) -> None:
    assets = {a["id"]: a for a in get(h, "/assets")["items"]}
    assert assets[book["home"]]["value"] == "220000.00"  # 200 000 x 110 / 100
    assert assets[book["home"]]["estimated"] is True
    assert float(assets[book["home"]]["debt"]) > 90000
    assert assets[book["car"]]["value"] != "0.00"
    detail = get(h, f"/loans/{book['loan']}")
    assert detail["payment"] == "554.60"
    schedule = get(h, f"/loans/{book['loan']}/schedule.json")
    assert len(schedule["installments"]) == 240
    for span in ("1y", "5y", "all"):
        assert get(h, f"/assets/{book['home']}/series.json?range={span}")["points"]
        assert get(h, f"/charts/networth/series.json?range={span}")["points"]
    net = get(h, "/networth")
    assert float(net["net"]) == pytest.approx(
        float(net["financial"])
        + sum(float(v) for v in net["assets_by_class"].values())
        - float(net["debts"])
    )
    get(h, f"/charts/networth/series.json?holder={book['holder']}")
    groups = get(h, "/reports/networth.json")["groups"]
    assert {"asset_real_estate", "asset_vehicle", "debt"} <= set(groups)
    calendar = get(h, "/forecast/calendar.json")
    assert "deposits" in calendar["totals"]
    kinds = {e["kind"] for d in calendar["days"] for e in d["events"]}
    assert "loan_payment" in kinds
    assert get(h, "/")["wealth"]["debts"] != "0.00"


def test_links_flow_protection_and_reports(h: Harness, book: dict[str, Any]) -> None:
    window = f"from={book['first']}&to={book['today']}"
    proposals = get(h, f"/loans/links?{window}")
    assert proposals["counts"]["proposals"] == 2
    row = proposals["rows"][0]
    key = {k: row[k] for k in ("loan_id", "kind", "seq", "movement_id")}
    post(h, "/loans/links/dismiss", key)
    dismissed = get(h, f"/loans/links?{window}&section=dismissed")
    assert dismissed["counts"]["proposals"] == 1
    post(h, f"/loans/links/{dismissed['rows'][0]['id']}/restore")
    post(
        h, "/loans/links/apply", {"all": True, "from": str(book["first"]), "to": str(book["today"])}
    )
    applied = get(h, f"/loans/links?{window}&section=applied")
    assert applied["counts"]["applied"] == 2
    # applying the same pair again is stale
    post(h, "/loans/links/apply", {"links": [key]}, status=409)

    movement = book["movements"][0]
    listed = get(h, "/movements?counted=1")["items"]
    linked = next(x for x in listed if x["id"] == movement)
    assert linked["loan_link"]["loan_id"] == book["loan"]
    assert float(linked["counted_amount"]) == -float(linked["loan_link"]["interest"])
    body = {
        "account_id": book["account"],
        "type": "withdrawal",
        "trade_date": linked["trade_date"],
        "amount": "-500",
        "currency": "EUR",
    }
    assert post(h, f"/movements/{movement}", body, status=409)["error"] == (
        "E_MOVEMENT_HAS_LOAN_LINK"
    )
    post(h, f"/movements/{movement}", {**body, "amount": "-554.60", "description": "note"})
    assert post(h, f"/loans/{book['loan']}/delete", status=409)["error"] == "E_LOAN_HAS_LINKS"
    schedule = get(h, f"/loans/{book['loan']}/schedule.json")
    assert sum(1 for x in schedule["installments"] if x["link"]) == 2
    page(h, f"/loans/{book['loan']}")
    page(h, f"/loans/links?section=applied&{window}")
    # a change that no longer covers a linked payment writes nothing
    update = {
        "name": "Mortgage",
        "purpose": "mortgage",
        "currency": "EUR",
        "principal": "1000000",
        "signed_on": str(add_months(book["first"], -1)),
        "first_payment_on": str(book["first"]),
        "n_payments": 24,
        "frequency": "monthly",
        "system": "french",
        "rate_type": "fixed",
        "initial_rate_pct": "3",
        "charge_account_id": book["account"],
    }
    conflict = post(h, f"/loans/{book['loan']}", update, status=409)
    assert conflict["error"] == "E_LOAN_LINK_CONFLICT"
    assert conflict["links"]
    assert get(h, f"/loans/{book['loan']}")["principal"] == "100000.00"
    post(h, f"/loans/links/{applied['rows'][0]['id']}/undo")
    post(h, f"/loans/links/{applied['rows'][1]['id']}/undo")


def test_loan_rates_events_export(h: Harness, book: dict[str, Any]) -> None:
    loan = book["loan"]
    day = add_months(book["first"], 12)
    rate = post(
        h,
        f"/loans/{loan}/rates",
        {"effective_from": str(day), "kind": "rate", "value_pct": "4"},
        status=201,
    )["id"]
    post(
        h,
        f"/loans/{loan}/rates/{rate}",
        {"effective_from": str(day), "kind": "rate", "value_pct": "3.5"},
    )
    event = post(
        h,
        f"/loans/{loan}/events",
        {"kind": "prepayment", "on_date": str(day), "amount": "1000", "mode": "reduce_term"},
        status=201,
    )["id"]
    post(
        h,
        f"/loans/{loan}/events/{event}",
        {"kind": "prepayment", "on_date": str(day), "amount": "2000", "mode": "reduce_payment"},
    )
    page(h, f"/loans/{loan}")
    bad = post(
        h,
        f"/loans/{loan}/events",
        {"kind": "grace", "on_date": str(day.replace(day=2)), "periods": 3},
        status=400,
    )
    assert bad["error"] == "E_LOAN_EVENT_DATE"
    post(h, f"/loans/{loan}/events/{event}/delete")
    post(h, f"/loans/{loan}/rates/{rate}/delete")
    post(h, f"/loans/{loan}/rates/{rate}/delete", status=404)
    for fmt in ("csv", "xlsx"):
        response = h.call("viewer", "GET", f"/loans/{loan}/schedule/export?format={fmt}")
        assert response.status_code == 200
        assert f"caudal-prestamo-{loan}-" in response.headers["content-disposition"]
    post(h, f"/loans/{loan}/archive")
    post(h, f"/loans/{loan}/archive", {"archived": "false"})


def test_assets_writes(h: Harness, book: dict[str, Any]) -> None:
    car = book["car"]
    valuation = {"on_date": str(book["today"]), "value": "9000", "origin": "appraisal"}
    vid = post(h, f"/assets/{car}/valuations", valuation, status=201)["id"]
    post(h, f"/assets/{car}/valuations/{vid}", {**valuation, "value": "9100"})
    assert get(h, f"/assets/{car}")["value"] == "9100.00"
    post(h, f"/assets/{car}/valuations/{vid}/delete")
    post(h, f"/assets/{car}/archive")
    assert car not in [a["id"] for a in get(h, "/assets")["items"]]
    post(h, f"/assets/{car}/archive", {"archived": False})
    post(h, f"/assets/{car}/sell", {"sold_on": str(book["today"]), "unlink": "0"})
    assert get(h, f"/assets/{car}")["value"] == "0.00"
    home = book["home"]
    sale = {"sold_on": str(book["today"]), "unlink": "0"}
    assert post(h, f"/assets/{home}/sell", sale, status=409)["error"] == "E_ASSET_HAS_DEBT"
    assert post(h, f"/assets/{home}/delete", status=409)["error"] == "E_ASSET_HAS_DEBT"
    assert post(h, f"/indices/{book['series']}/delete", status=409)["error"] == "E_SERIES_IN_USE"
    post(h, f"/assets/{car}/delete")
    get(h, f"/assets/{car}", status=404)


def test_index_points_csv_and_review(h: Harness, book: dict[str, Any]) -> None:
    series = book["series"]
    content = f"series;date;value\nown-1;{add_months(book['first'], 4)};111.5\n".encode()
    response = h.call(
        "admin",
        "POST",
        "/indices/upload",
        files={"file": ("x.csv", content, "text/csv")},
        headers=dict(JSON),
    )
    assert response.status_code == 200, response.text
    assert response.json()["written"] == 1
    bad = h.call(
        "admin",
        "POST",
        "/indices/upload",
        files={"file": ("x.csv", b"series;date;value\nnope;2025-01-01;1\n", "text/csv")},
        headers=dict(JSON),
    )
    assert bad.status_code == 400
    assert bad.json()["errors"] == [{"row": 2, "code": "E_SERIES_NOT_FOUND"}]
    on = add_months(book["first"], 5)
    with h.services.factory.begin() as session:
        session.add(
            m.ValueIndex(
                series_id=series,
                on_date=on,
                value=Decimal(500),
                origin=m.IndexOrigin.DOWNLOAD,
                needs_review=True,
            )
        )
    assert get(h, f"/indices/{series}")["review"]
    page(h, f"/indices/{series}")
    post(h, f"/indices/{series}/points/review", {"date": str(on), "accept": "1"})
    post(h, f"/indices/{series}/points/delete", {"date": str(on)})
    post(h, f"/indices/{series}", {"name": "Renamed", "active": True})
    # no source is enabled: nothing leaves the machine
    for path, body in (("/indices/search", {"source": "ine", "q": "general"}),
                       ("/indices/confirm", {"source": "ine", "code": "IPV1"})):  # fmt: skip
        assert post(h, path, body, status=400)["error"] == "E_PROVIDER_DISABLED"
    assert post(h, "/indices/refresh")["sources"] == {}
    post(h, "/indices/refresh", status=429)


@pytest.mark.parametrize(
    "path",
    ["/assets", "/loans", "/indices", "/networth", "/loans/links", "/assets/1", "/loans/1"],
)
def test_guest_is_denied(h: Harness, book: dict[str, Any], path: str) -> None:
    assert get(h, path, who="guest", status=403) == {"error": "E_FORBIDDEN"}


@pytest.mark.parametrize(
    "path",
    ["/assets", "/loans", "/indices", "/loans/links/apply", "/indices/refresh"],
)
def test_viewer_cannot_write_and_csrf_is_required(h: Harness, path: str) -> None:
    post(h, path, {}, who="viewer", status=403)
    assert h.call("admin", "POST", path, json_body={}, csrf=False).status_code == 403


def test_audit_holds_no_names_or_amounts(h: Harness, book: dict[str, Any]) -> None:
    with h.services.factory() as session:
        details = " ".join(x.detail or "" for x in session.query(m.AuditLog))
    for secret in ("Mortgage", "Home", "Person One", "554", "200000", "100000", "Own prices"):
        assert secret not in details


def test_export_and_wipe_include_the_new_tables(h: Harness, book: dict[str, Any]) -> None:
    from app.api.routes.settings_routes import _WIPE_ORDER
    from app.api.routes.system import _EXPORT_TABLES

    for model in (m.Asset, m.Loan, m.LoanPaymentLink, m.ValueSeries):
        assert model in _EXPORT_TABLES
        assert model in _WIPE_ORDER
    response = h.call("admin", "POST", "/settings/wipe", json_body={"confirmation": "confirm"})
    assert response.status_code == 200, response.text
    assert get(h, "/assets")["items"] == []
