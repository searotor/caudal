"""Forecast and report routes (SPEC 9, phase 8a): happy paths, denials, links and exports."""

from __future__ import annotations

import csv
import io
import re
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import pytest
from sqlalchemy import select

from app.api.routes.lookups import reference_names
from app.cashflow.keys import cp_key
from app.core.calc.cashflow import add_months, month_start
from app.core.types import SYSTEM_ACTOR, MovementType
from app.db import models as m
from app.forecast.service import ForecastService
from app.imports.readers.xlsx import XlsxReader
from app.imports.types import FileOptions, Limits
from tests.api.conftest import Harness, ha_headers

JSON = {"Accept": "application/json"}
HTML = {"Accept": "text/html,application/xhtml+xml"}
EVIL = '=HYPERLINK("x")'
SENTINEL = "Zyxwv Payee"
TODAY = datetime.now(UTC).date()
THIS = month_start(TODAY)
LAST = add_months(THIS, -1)


def get(h: Harness, path: str, who: str = "viewer", **kw: Any) -> Any:
    return h.call(who, "GET", path, headers=kw.pop("headers", JSON), **kw)


def post(h: Harness, path: str, body: Any = None, who: str = "admin", **kw: Any) -> Any:
    return h.call(who, "POST", path, json_body={} if body is None else body, headers=JSON, **kw)


@pytest.fixture
def world(harness: Harness) -> dict[str, int]:
    """Six complete months: a salary, a rent, a variable purchase; all invented."""
    ids: dict[str, int] = {}
    with harness.services.factory.begin() as s:
        inst = m.Institution(name="Bank")
        holder = m.Holder(display_name="Ana", sensor_slug="ana")
        s.add_all([inst, holder])
        s.flush()
        account = m.Account(
            institution_id=inst.id, name="Current", type=m.AccountType.CURRENT, currency="EUR",
            cash_tracking=True, counts_as_liquidity=True, track_cashflow=True,
        )  # fmt: skip
        s.add(account)
        s.flush()
        s.add(m.AccountHolder(account_id=account.id, holder_id=holder.id, share_pct=Decimal(50)))
        cats = {
            key: s.scalars(select(m.Category.id).where(m.Category.system_key == key)).one()
            for key in ("income.salary", "expense.food", "expense.food.groceries")
        }
        ids = {"account": account.id, "holder": holder.id, **{k: v for k, v in cats.items()}}
        seq = 0
        for back in range(6, 0, -1):
            month = add_months(THIS, -back)
            rows: list[tuple[int, str, int | None, str | None]] = [
                (1, "2000.00", cats["income.salary"], SENTINEL),
                (3, "-800.00", None, "Landlord"),
                (10, "-120.00", cats["expense.food.groceries"], EVIL),
                (11, "-30.00", None, None),
            ]
            for day, amount, category, party in rows:
                seq += 1
                value = Decimal(amount)
                s.add(
                    m.Movement(
                        account_id=account.id,
                        type=MovementType.CONTRIBUTION if value > 0 else MovementType.WITHDRAWAL,
                        trade_date=month.replace(day=day),
                        seq=seq,
                        amount=value,
                        currency="EUR",
                        origin=m.MovementOrigin.MANUAL,
                        counterparty=party,
                        category_id=category,
                        category_source=None if category is None else m.CategorySource.MANUAL,
                    )
                )
    harness.services.summary.invalidate()
    return ids


def _item(**kw: Any) -> dict[str, Any]:
    return {
        "direction": "expense",
        "name": "Rent",
        "amount": "800.00",
        "currency": "EUR",
        "first_due": LAST.replace(day=3).isoformat(),
        "recurrence": "monthly",
        **kw,
    }


def _follow(h: Harness, href: str) -> Decimal:
    """Sum of the movements behind a drill-down link."""
    assert href.startswith("/movements?")
    data = get(h, href).json()
    assert data["total"] == len(data["items"])
    return sum((Decimal(i["amount"]) for i in data["items"]), Decimal(0))


# ----------------------------------------------------------------------------- items


def test_items_create_update_delete_and_refusals(harness: Harness, world: dict[str, int]) -> None:
    body = _item(amount_kind="variable", amount_min="700", amount_max="900", active=True)
    body["months"] = [str(LAST.month), str(add_months(LAST, 6).month)]
    body["recurrence"] = "months"
    r = post(harness, "/forecast/items", body)
    assert r.status_code == 201, r.text
    ident = r.json()["id"]
    [item] = get(harness, "/forecast/items").json()["items"]
    assert (item["months"], item["amount_min"], item["origin"]) == (
        sorted(int(x) for x in body["months"]),
        "700.00",
        "manual",
    )
    assert post(harness, f"/forecast/items/{ident}", _item(name="Home")).status_code == 200
    assert get(harness, "/forecast/items").json()["items"][0]["name"] == "Home"
    for bad in (
        _item(extra=1),
        _item(amount="0"),
        _item(direction="other"),
        _item(recurrence="months"),
        _item(category_id=world["income.salary"]),
        _item(account_id=99999),
    ):
        r = post(harness, "/forecast/items", bad)
        assert r.status_code == 400, (bad, r.text)
    for who in ("viewer", "guest"):
        assert post(harness, "/forecast/items", _item(), who=who).status_code == 403
        assert post(harness, f"/forecast/items/{ident}/delete", who=who).status_code == 403
    assert post(harness, "/forecast/items", _item(), csrf=False).status_code == 403
    assert post(harness, "/forecast/items/99999", _item()).status_code == 404
    assert post(harness, f"/forecast/items/{ident}/delete").status_code == 200
    assert get(harness, "/forecast/items").json()["items"] == []
    with harness.services.factory() as s:
        actions = [a.action for a in s.scalars(select(m.AuditLog))]
    assert any(a.startswith("planned_item") for a in actions)


def test_scenarios_calendar_and_pages(harness: Harness, world: dict[str, int]) -> None:
    assert post(harness, "/forecast/items", _item()).status_code == 201
    data = get(harness, "/forecast/scenarios.json").json()
    assert len(data["points"]) == data["horizon_months"] == 12
    assert data["unplanned"]["months"] == 6
    assert data["points"][0]["estimated"] is not None
    cal = get(harness, "/forecast/calendar.json").json()
    assert cal["days"]
    assert cal["totals"]["expense"] == "1600.00"
    for path in (
        "/forecast",
        "/forecast/calendar",
        "/forecast/items",
        "/budget",
        "/forecast/proposals",
        "/forecast/proposals?section=dismissed",
    ):
        for who in ("admin", "viewer"):
            page = get(harness, path, who, headers=HTML)
            assert page.status_code == 200, (path, page.text[:500])
        assert get(harness, path, "guest").status_code == 403
    for bad in (
        "/forecast/actual?month=2025-13",
        "/forecast/links?from=2000-01-01&to=2025-01-01",
        "/forecast/links?section=x",
        "/forecast/proposals?other=1",
    ):
        assert get(harness, bad).status_code == 400, bad


# ----------------------------------------------------------------------------- proposals


def test_proposals_accept_dismiss_and_restore(harness: Harness, world: dict[str, int]) -> None:
    data = get(harness, "/forecast/proposals").json()
    by_name = {p["name"]: p for p in data["proposals"]}
    assert {SENTINEL, "Landlord", EVIL[:80]} <= set(by_name)
    rent = by_name["Landlord"]
    assert SENTINEL not in rent["href"]
    assert "Landlord" not in rent["href"]
    assert _follow(harness, rent["href"]) == sum(Decimal(x["amount"]) for x in rent["movements"])
    group = {k: rent[k] for k in ("direction", "group_kind", "group_key")}
    form = {
        **group,
        "rule": rent["rule"],
        "name": rent["name"],
        "amount_kind": rent["amount_kind"],
        "amount": rent["expected"],
        "currency": rent["currency"],
        "first_due": rent["first_due"],
        "recurrence": rent["recurrence"],
    }
    assert post(harness, "/forecast/proposals/accept", form, who="viewer").status_code == 403
    assert post(harness, "/forecast/proposals/accept", form).status_code == 201
    again = post(harness, "/forecast/proposals/accept", form)
    assert (again.status_code, again.json()["error"]) == (409, "E_PROPOSAL_STALE")
    pay = by_name[SENTINEL]
    group = {k: pay[k] for k in ("direction", "group_kind", "group_key")}
    assert post(harness, "/forecast/proposals/dismiss", group, who="viewer").status_code == 403
    assert post(harness, "/forecast/proposals/dismiss", group).status_code == 200
    names = [p["name"] for p in get(harness, "/forecast/proposals").json()["proposals"]]
    assert SENTINEL not in names
    [gone] = get(harness, "/forecast/proposals?section=dismissed").json()["dismissed"]
    assert gone["label"] == SENTINEL
    path = f"/forecast/proposals/{gone['id']}/restore"
    assert post(harness, path, who="viewer").status_code == 403
    assert post(harness, path).status_code == 200
    names = [p["name"] for p in get(harness, "/forecast/proposals").json()["proposals"]]
    assert SENTINEL in names
    unknown = {"direction": "expense", "group_kind": "counterparty", "group_key": "0" * 64}
    assert post(harness, "/forecast/proposals/dismiss", unknown).status_code in {404, 409}


# ----------------------------------------------------------------------------- links


def test_extraordinary_movements_are_not_proposed(harness: Harness, world: dict[str, int]) -> None:
    """1.1.2. What the user set apart does not come back every month."""
    with harness.services.factory.begin() as s:
        for row in s.scalars(select(m.Movement).where(m.Movement.counterparty == SENTINEL)):
            row.extraordinary = "yes"
    harness.services.data_changed()
    names = {p["name"] for p in get(harness, "/forecast/proposals").json()["proposals"]}
    assert "Landlord" in names
    assert SENTINEL not in names


def test_links_apply_undo_restore_dismiss(harness: Harness, world: dict[str, int]) -> None:
    item = post(harness, "/forecast/items", _item()).json()["id"]
    with harness.services.factory.begin() as s:
        row = s.get(m.PlannedItem, item)
        assert row is not None
        row.tracked_from = add_months(THIS, -7)
        row.first_due = add_months(THIS, -6).replace(day=3)
    window = f"from={add_months(THIS, -3).isoformat()}&to={TODAY.isoformat()}"
    links = get(harness, f"/forecast/links?{window}").json()["links"]
    assert links["counts"]["proposals"] >= 2
    first = links["rows"][0]
    key = {k: first[k] for k in ("item_id", "due", "movement_id")}
    assert post(harness, "/forecast/links/apply", {"links": [key]}, who="viewer").status_code == 403
    r = post(harness, "/forecast/links/apply", {"links": [key]})
    assert r.status_code == 200, r.text
    assert post(harness, "/forecast/links/apply", {"links": [key]}).status_code == 409
    assert _follow(harness, f"/movements?planned_item={item}") == Decimal("-800.00")
    applied = get(harness, f"/forecast/links?{window}&section=applied").json()["links"]["rows"]
    link = applied[0]["id"]
    assert post(harness, f"/forecast/links/{link}/undo", who="viewer").status_code == 403
    assert post(harness, f"/forecast/links/{link}/undo").status_code == 200
    assert post(harness, f"/forecast/links/{link}/restore", who="viewer").status_code == 403
    dismissed = get(harness, f"/forecast/links?{window}&section=dismissed").json()["links"]
    [gone] = dismissed["rows"]
    assert post(harness, f"/forecast/links/{gone['id']}/restore").status_code == 200
    assert post(harness, "/forecast/links/dismiss", key, who="viewer").status_code == 403
    assert post(harness, "/forecast/links/dismiss", key).status_code == 200
    all_body = {"all": "1", "from": add_months(THIS, -3).isoformat(), "to": TODAY.isoformat()}
    r = post(harness, "/forecast/links/apply", all_body)
    assert r.status_code == 200
    assert r.json()["applied"] >= 1
    for bad in ({}, {"all": "1"}, {"links": []}, {**all_body, "links": [key]}):
        assert post(harness, "/forecast/links/apply", bad).status_code == 400, bad
    month = get(harness, f"/forecast/links?month={LAST:%Y-%m}").json()
    assert month["month"] == f"{LAST:%Y-%m}"
    assert month["planned"]["totals"]["expense"]["planned"] == "800.00"


# ----------------------------------------------------------------------------- reports


REF = f"period=month&ref={LAST:%Y-%m}"


def test_every_report_and_its_drill_down_links(harness: Harness, world: dict[str, int]) -> None:
    b = get(harness, f"/reports/breakdown.json?{REF}&compare=prev").json()
    assert (b["income"]["total"], b["expense"]["total"]) == ("2000.00", "950.00")
    for side, sign in (("income", 1), ("expense", -1)):
        for row in b[side]["rows"]:
            assert _follow(harness, row["href"]) == sign * Decimal(row["value"]), row
    cid = world["expense.food"]
    series = get(harness, f"/reports/category/{cid}.json?{REF}").json()
    assert series["total"] == "720.00"
    assert get(harness, f"/reports/compare.json?{REF}&compare=prev").status_code == 200
    flow = get(harness, f"/reports/flow.json?{REF}").json()
    assert "geometry" not in flow
    heat = get(harness, f"/reports/heatmap.json?{REF}&side=expense").json()
    assert heat["total"] == "5700.00"
    ranking = get(harness, f"/reports/counterparties.json?{REF}&side=expense").json()
    linked = [r for r in ranking["rows"] if r["href"]]
    assert len(linked) == 2  # the movements without any text have no key to filter by
    for row in linked:
        assert SENTINEL not in row["href"]
        assert "Landlord" not in row["href"]
        assert _follow(harness, row["href"]) == -Decimal(row["value"])
    net = get(harness, "/reports/networth.json?range=1y").json()
    assert net["points"]
    rate = get(harness, "/reports/savings-rate.json").json()
    assert rate["points"][-1]["income"] == "2000.00"
    assert _follow(harness, rate["points"][-1]["income_href"]) == Decimal("2000.00")
    fixed = get(harness, "/reports/fixed-variable.json").json()
    last = fixed["points"][-1]
    assert Decimal(last["fixed"]) + Decimal(last["variable"]) == Decimal("950.00")
    assert last["groups"]
    half = get(harness, f"/reports/breakdown.json?{REF}&holder={world['holder']}").json()
    assert half["income"]["total"] == "1000.00"


TABS = (
    "breakdown",
    "category",
    "compare",
    "flow",
    "heatmap",
    "counterparties",
    "networth",
    "savings_rate",
    "fixed_variable",
)


@pytest.mark.parametrize("tab", TABS)
def test_report_pages_and_fragments(harness: Harness, world: dict[str, int], tab: str) -> None:
    path = f"/reports?tab={tab}"
    if tab == "category":
        assert get(harness, path, headers=HTML).status_code == 200
        path += f"&category_id={world['expense.food']}"
    page = get(harness, path, headers=HTML)
    assert page.status_code == 200, page.text[:2000]
    assert EVIL not in page.text  # escaped
    extra = dict(HTML, **{"HX-Request": "true"})
    fragment = get(harness, path, headers=extra)
    assert fragment.status_code == 200
    assert "<html" not in fragment.text
    assert get(harness, path, "guest").status_code == 403


def test_report_filters_know_the_holder_shares(harness: Harness, world: dict[str, int]) -> None:
    actor_free = reference_names(harness.services, SYSTEM_ACTOR, "es")
    [account] = actor_free["accounts"]
    [share] = account["holders"]
    assert share["holder_id"] == world["holder"]
    assert Decimal(share["share_pct"]) == 50
    assert isinstance(share["share_pct"], str)


def test_report_refusals(harness: Harness, world: dict[str, int]) -> None:
    for bad in (
        "/reports?tab=nope",
        "/reports?nope=1",
        "/reports/breakdown.json?period=month&ref=2025-13",
        "/reports/breakdown.json?account=999999",
        "/reports/breakdown.json?period=range&from=2000-01-01&to=2025-01-01",
        "/reports/breakdown.json?account=1%20or%201",
        "/reports/heatmap.json?side=both",
        "/reports/export?report=nope&format=csv",
        "/reports/export?report=breakdown&format=pdf",
    ):
        r = get(harness, bad)
        assert r.status_code == 400, (bad, r.status_code, r.text)
    assert get(harness, "/reports/category/999999.json").status_code in {400, 404}
    assert get(harness, "/reports/breakdown.json", "guest").status_code == 403
    extra = ha_headers("viewer") if harness.mode.value == "ingress" else {}
    assert harness.clients["viewer"].post("/reports/export", headers=extra).status_code in {
        403,
        404,
        405,
    }


def test_exports_are_protected_against_formulas(harness: Harness, world: dict[str, int]) -> None:
    base = f"/reports/export?report=counterparties&side=expense&{REF}"
    r = get(harness, base + "&format=csv")
    assert r.status_code == 200
    assert r.headers["content-disposition"] == (
        f'attachment; filename="caudal-counterparties-{TODAY:%Y%m%d}.csv"'
    )
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))
    texts = [c for row in rows for c in row]
    assert "'" + EVIL in texts
    assert EVIL not in texts
    x = get(harness, base + "&format=xlsx")
    assert x.status_code == 200
    assert x.content[:2] == b"PK"
    for report in (t for t in TABS if t != "networth"):
        url = f"/reports/export?report={report}&format=csv&{REF}"
        if report == "category":
            url += f"&category_id={world['expense.food']}"
        r = get(harness, url)
        assert r.status_code == 200, (url, r.text)
    r = get(harness, "/reports/export?report=networth&format=csv")
    assert r.json()["error"] == "E_REPORT_EXPORT"
    with harness.services.factory() as s:
        entries = list(s.scalars(select(m.AuditLog).where(m.AuditLog.action == "report.export")))
    assert entries
    assert all(SENTINEL not in str(e.detail) for e in entries)
    assert get(harness, base + "&format=csv", "guest").status_code == 403


# ----------------------------------------------------------------------------- movement filters


def test_movement_filters(harness: Harness, world: dict[str, int]) -> None:
    span = f"from={LAST.isoformat()}&to={TODAY.isoformat()}"

    def amounts(query: str) -> list[str]:
        data = get(harness, f"/movements?{query}&{span}").json()
        return sorted(i["amount"] for i in data["items"])

    assert amounts("uncategorized=income") == []
    assert len(amounts("uncategorized=expense")) == 2
    food = world["expense.food"]
    assert amounts(f"category={food}") == []
    assert len(amounts(f"category={food}&children=1")) == 1
    assert len(amounts(f"category={food}&children=1&uncategorized=expense")) == 3
    assert len(amounts(f"account={world['account']}&counted=1")) == 4
    assert len(amounts(f"holder={world['holder']}")) == 4
    assert amounts("holder=999999") == []
    key = get(harness, f"/reports/counterparties.json?{REF}&side=income").json()["rows"][0]["href"]
    query = dict(parse_qsl(urlsplit(key).query))
    assert len(query["cp"]) == 64
    assert amounts(f"cp={query['cp']}&side=income") == ["2000.0000"] or amounts(
        f"cp={query['cp']}&side=income"
    ) == ["2000.00"]
    assert amounts(f"cp={query['cp']}&side=expense") == []
    for bad in (
        f"/movements?cp={query['cp']}",
        "/movements?cp=zz",
        "/movements?category=0",
        "/movements?uncategorized=both",
        "/movements?side=x",
    ):
        assert get(harness, bad).status_code == 400, bad


# ----------------------------------------------------------------------------- 5.12, privacy


def test_calendar_example(harness: Harness) -> None:
    with harness.services.factory.begin() as s:
        inst = m.Institution(name="Bank")
        s.add(inst)
        s.flush()
        s.add(
            m.Account(
                institution_id=inst.id,
                name="D",
                type=m.AccountType.TERM_DEPOSIT,
                currency="EUR",
                cash_tracking=True,
                counts_as_liquidity=False,
                track_cashflow=False,
                maturity_on=date(2025, 5, 15),
            )
        )
        for name, direction, amount, first, recurrence in (
            ("Salary", "income", "2000", date(2025, 4, 28), "monthly"),
            ("Rent", "expense", "800", date(2025, 4, 1), "monthly"),
            ("Power", "expense", "100", date(2025, 4, 15), "monthly"),
            ("Insurance", "expense", "300", date(2025, 5, 20), "yearly"),
        ):
            s.add(
                m.PlannedItem(
                    direction=m.PlannedDirection(direction),
                    name=name,
                    amount=Decimal(amount),
                    currency="EUR",
                    first_due=first,
                    recurrence=m.Recurrence(recurrence),
                    tracked_from=date(2025, 4, 1),
                    active=True,
                )
            )
    service = ForecastService(
        harness.services.factory,
        secret=harness.services.secret,
        today=lambda: date(2025, 4, 10),
    )
    data = service.calendar(SYSTEM_ACTOR)
    assert data["end"] == date(2025, 6, 8)
    assert data["totals"] == {"income": "4000.00", "expense": "2100.00", "deposits": "0.00"}
    events = {(d["date"], e["name"]) for d in data["days"] for e in d["events"]}
    assert (date(2025, 5, 15), "D") in events
    assert (date(2025, 6, 1), "Rent") in events
    assert [(p["name"], p["date"], p["status"]) for p in data["past"]] == [
        ("Rent", date(2025, 4, 1), "overdue")
    ]


HREF_VALUES = {
    "from": r"\d{4}-\d{2}-\d{2}",
    "to": r"\d{4}-\d{2}-\d{2}",
    "account": r"\d+",
    "holder": r"\d+",
    "category": r"\d+",
    "children": r"1",
    "counted": r"1",
    "uncategorized": r"income|expense",
    "cp": r"[0-9a-f]{64}",
    "side": r"income|expense",
    "planned_item": r"\d+",
}


def _hrefs(data: Any) -> list[str]:
    if isinstance(data, dict):
        return [
            h
            for key, value in data.items()
            for h in ([value] if key.endswith("href") and value else _hrefs(value))
        ]
    if isinstance(data, list):
        return [h for value in data for h in _hrefs(value)]
    return []


def test_links_carry_only_ids_dates_and_keys(harness: Harness, world: dict[str, int]) -> None:
    seen = 0
    for path in (
        f"/reports/breakdown.json?{REF}&compare=prev&account={world['account']}",
        f"/reports/category/{world['expense.food']}.json?{REF}",
        f"/reports/compare.json?{REF}&compare=prev",
        f"/reports/flow.json?{REF}",
        f"/reports/heatmap.json?{REF}",
        f"/reports/counterparties.json?{REF}&holder={world['holder']}",
        "/reports/savings-rate.json",
        "/reports/fixed-variable.json",
        "/forecast/proposals",
    ):
        for href in _hrefs(get(harness, path).json()):
            seen += 1
            parts = urlsplit(href)
            assert parts.path == "/movements", href
            for key, value in parse_qsl(parts.query, keep_blank_values=True):
                assert re.fullmatch(HREF_VALUES[key], value), (path, key, value)
    assert seen > 20


def test_counterparty_keys_depend_on_the_secret() -> None:
    assert cp_key(b"a" * 32, "Payee") != cp_key(b"b" * 32, "Payee")
    assert cp_key(b"a" * 32, "Payee") != cp_key(b"a" * 32, "Payee", field="desc")


def test_the_xlsx_has_the_cells_of_the_csv_and_no_formulas(
    harness: Harness, world: dict[str, int]
) -> None:
    base = f"/reports/export?report=counterparties&side=expense&{REF}&format="
    table = list(
        csv.reader(
            io.StringIO(get(harness, base + "csv").content.decode("utf-8-sig")), delimiter=";"
        )
    )
    content = get(harness, base + "xlsx").content
    book = XlsxReader().read(content, FileOptions(), Limits())
    [sheet] = book.sheets
    assert len(sheet.rows) == len(table)
    for got, want in zip(sheet.rows, table, strict=True):
        for cell, text in zip(got, want, strict=False):
            if isinstance(cell, int | float | Decimal):
                assert Decimal(str(cell)) == Decimal(text.replace(",", "."))  # CSV in Spanish
            else:
                assert (cell or "") == text
    with zipfile.ZipFile(io.BytesIO(content)) as z:
        for name in z.namelist():
            xml = z.read(name)
            assert b"<f>" not in xml
            assert b"<f " not in xml
            assert b"External" not in xml
            assert "vba" not in name.lower()


def test_too_many_movements_propose_nothing(
    harness: Harness, world: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.forecast.service.RECUR_SCAN_MAX", 3)
    data = get(harness, "/forecast/proposals").json()
    assert data["proposals"] == []
    assert data["warnings"] == ["W_RECUR_TRUNCATED"]


def test_a_deleted_movement_takes_its_link_along(harness: Harness, world: dict[str, int]) -> None:
    item = post(harness, "/forecast/items", _item()).json()["id"]
    with harness.services.factory.begin() as s:
        movement = s.scalars(
            select(m.Movement).where(m.Movement.amount == Decimal("-800.00"))
        ).first()
        assert movement is not None
        s.add(
            m.PlannedLink(
                item_id=item,
                due_on=movement.trade_date,
                movement_id=movement.id,
                status=m.PlannedLinkStatus.APPLIED,
                created_by="u",
            )
        )
        s.flush()
        s.delete(movement)
    with harness.services.factory() as s:
        assert list(s.scalars(select(m.PlannedLink))) == []


def test_a_proposal_of_a_foreign_account_keeps_its_currency_and_links(harness: Harness) -> None:
    with harness.services.factory.begin() as s:
        inst = m.Institution(name="Bank")
        s.add(inst)
        s.flush()
        account = m.Account(
            institution_id=inst.id, name="Dollars", type=m.AccountType.CURRENT, currency="USD",
            cash_tracking=True, counts_as_liquidity=False, track_cashflow=True,
        )  # fmt: skip
        s.add(account)
        s.flush()
        s.add(m.FxRate(currency="USD", on_date=date(2020, 1, 1), per_eur=Decimal("1.25"),
                       source=m.FxSource.MANUAL))  # fmt: skip
        for back in range(5, 0, -1):
            s.add(
                m.Movement(
                    account_id=account.id,
                    type=MovementType.WITHDRAWAL,
                    trade_date=add_months(THIS, -back).replace(day=4),
                    seq=back,
                    amount=Decimal("-50.00"),
                    currency="USD",
                    origin=m.MovementOrigin.MANUAL,
                    counterparty="Dollar Stream",
                )
            )
    [p] = get(harness, "/forecast/proposals").json()["proposals"]
    assert (p["currency"], p["expected"], p["amount_kind"]) == ("USD", "50.00", "fixed")
    form = {k: p[k] for k in ("direction", "group_kind", "group_key", "name", "currency")}
    form |= {k: p[k] for k in ("amount_kind", "first_due", "recurrence", "rule")}
    form["amount"] = p["expected"]
    ident = post(harness, "/forecast/proposals/accept", form).json()["id"]
    with harness.services.factory.begin() as s:
        row = s.get(m.PlannedItem, ident)
        assert row is not None
        assert row.currency == "USD"
        row.tracked_from = add_months(THIS, -6)
        row.first_due = add_months(THIS, -5).replace(day=4)
    window = f"from={add_months(THIS, -5).isoformat()}&to={TODAY.isoformat()}"
    links = get(harness, f"/forecast/links?{window}").json()["links"]
    assert links["counts"]["proposals"] >= 4
    assert {r["currency"] for r in links["rows"]} == {"USD"}


def test_accepting_needs_the_rule_that_was_proposed(
    harness: Harness, world: dict[str, int]
) -> None:
    by_name = {p["name"]: p for p in get(harness, "/forecast/proposals").json()["proposals"]}
    p = by_name["Landlord"]
    form = {k: p[k] for k in ("direction", "group_kind", "group_key", "name", "currency")}
    form |= {k: p[k] for k in ("amount_kind", "first_due")}
    form |= {"amount": p["expected"], "recurrence": "quarterly"}  # the item itself is editable
    stale = post(harness, "/forecast/proposals/accept", {**form, "rule": "yearly:"})
    assert (stale.status_code, stale.json()["error"]) == (409, "E_PROPOSAL_STALE")
    assert post(harness, "/forecast/proposals/accept", form).status_code == 400  # no rule
    assert (
        post(harness, "/forecast/proposals/accept", {**form, "rule": p["rule"]}).status_code == 201
    )


def test_the_counterparty_filter_reads_a_bounded_number_of_rows(
    harness: Harness, world: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.api.routes.movements.CP_SCAN_MAX", 3)
    span = f"from={LAST.isoformat()}&to={TODAY.isoformat()}"
    r = get(harness, f"/movements?cp={'0' * 64}&{span}")
    assert (r.status_code, r.json()["error"]) == (400, "E_REPORT_RANGE")
