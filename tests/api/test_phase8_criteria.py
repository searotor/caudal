"""SPEC 13 row 8a: rules of the forecast and of the drill-down links, through the routes."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qsl, urlsplit

import pytest
from sqlalchemy import func, select

from app.core.calc.cashflow import add_months
from app.core.types import MovementType
from app.db import models as m
from tests.api.conftest import Harness
from tests.api.test_forecast_reports import (  # noqa: F401 - `world` is a fixture
    LAST,
    THIS,
    TODAY,
    _item,
    get,
    post,
    world,
)
from tests.calc.test_reports import CATS as BOOK_CATS
from tests.calc.test_reports import KEYS, book


def _old_item(h: Harness, **kw: Any) -> int:
    """A monthly rent tracked since seven months ago."""
    ident = int(post(h, "/forecast/items", _item(**kw)).json()["id"])
    with h.services.factory.begin() as s:
        row = s.get(m.PlannedItem, ident)
        assert row is not None
        row.tracked_from = add_months(THIS, -7)
        row.first_due = add_months(THIS, -6).replace(day=3)
    return ident


def _window() -> str:
    return f"from={add_months(THIS, -3).isoformat()}&to={TODAY.isoformat()}"


def _movements(h: Harness) -> list[dict[str, Any]]:
    with h.services.factory() as s:
        columns = m.Movement.__table__.columns
        return [
            {c.name: getattr(row, c.key) for c in columns}
            for row in s.scalars(select(m.Movement).order_by(m.Movement.id))
        ]


def test_short_history_is_warned(harness: Harness) -> None:
    data = get(harness, "/forecast/scenarios.json").json()
    assert "W_FORECAST_SHORT_HISTORY" in data["warnings"]
    assert data["points"][0]["estimated"] is None


def test_proposals_read_only_and_accepting_marks_the_origin(
    harness: Harness,
    world: dict[str, int],  # noqa: F811
) -> None:
    def counts() -> tuple[int | None, int | None]:
        with harness.services.factory() as s:
            return (
                s.scalar(select(func.count()).select_from(m.PlannedItem)),
                s.scalar(select(func.count()).select_from(m.ForecastDismissal)),
            )

    before = counts()
    found = get(harness, "/forecast/proposals").json()["proposals"]
    get(harness, "/forecast/proposals?section=dismissed")
    assert counts() == before
    p = next(x for x in found if x["name"] == "Landlord")
    form = {k: p[k] for k in ("direction", "group_kind", "group_key", "name", "currency", "rule")}
    form |= {k: p[k] for k in ("amount_kind", "first_due", "recurrence")}
    form["amount"] = p["expected"]
    ident = post(harness, "/forecast/proposals/accept", form).json()["id"]
    with harness.services.factory() as s:
        row = s.get(m.PlannedItem, ident)
        assert row is not None
        assert row.origin is m.PlannedOrigin.DETECTED
        assert row.counterparty_key == p["group_key"]


def test_applying_and_undoing_a_link_changes_no_movement(
    harness: Harness,
    world: dict[str, int],  # noqa: F811
) -> None:
    _old_item(harness)
    before = _movements(harness)
    first = get(harness, f"/budget/{THIS:%Y-%m}?{_window()}").json()["links"]["rows"][0]
    key = {k: first[k] for k in ("item_id", "due", "movement_id")}
    assert post(harness, "/forecast/links/apply", {"links": [key]}).status_code == 200
    assert _movements(harness) == before
    url = f"/budget/{THIS:%Y-%m}?{_window()}&section=applied"
    [applied] = get(harness, url).json()["links"]["rows"]
    assert post(harness, f"/forecast/links/{applied['id']}/undo").status_code == 200
    assert _movements(harness) == before


def test_too_many_movements_propose_no_links(
    harness: Harness,
    world: dict[str, int],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _old_item(harness)
    monkeypatch.setattr("app.forecast.actual.LINK_SCAN_MAX", 3)
    links = get(harness, f"/budget/{THIS:%Y-%m}?{_window()}").json()["links"]
    assert links["warnings"] == ["W_LINK_TRUNCATED"]
    assert links["rows"] == []
    assert links["counts"]["proposals"] == 0


def test_the_link_window_counts_both_ends(harness: Harness) -> None:
    start = date(2024, 1, 1)
    for days, status in ((731, 200), (732, 400)):
        end = start + timedelta(days=days - 1)
        r = get(harness, f"/budget/{THIS:%Y-%m}?from={start}&to={end}")
        assert r.status_code == status, (days, r.text)
    assert r.json()["error"] == "E_LINK_RANGE"


def test_an_item_with_links_keeps_its_direction(
    harness: Harness,
    world: dict[str, int],  # noqa: F811
) -> None:
    ident = _old_item(harness)
    everything = {"all": "1", "from": add_months(THIS, -3).isoformat(), "to": TODAY.isoformat()}
    assert post(harness, "/forecast/links/apply", everything).json()["applied"] >= 3
    r = post(harness, f"/forecast/items/{ident}", _item(direction="income"))
    assert (r.status_code, r.json()["error"]) == (409, "E_ITEM_HAS_LINKS")
    assert post(harness, f"/forecast/items/{ident}", _item(name="Other")).status_code == 200
    url = f"/budget/{THIS:%Y-%m}?{_window()}&section=applied"
    for link in get(harness, url).json()["links"]["rows"]:
        post(harness, f"/forecast/links/{link['id']}/undo")
    r = post(harness, f"/forecast/items/{ident}", _item(direction="income"))
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("how", ["internal", "transfer"])
def test_a_link_whose_movement_no_longer_counts_links_nothing(
    harness: Harness,
    world: dict[str, int],  # noqa: F811
    how: str,
) -> None:
    ident = _old_item(harness)
    everything = {"all": "1", "from": add_months(THIS, -3).isoformat(), "to": TODAY.isoformat()}
    post(harness, "/forecast/links/apply", everything)
    path = f"/budget/{LAST:%Y-%m}"

    def line() -> dict[str, Any]:
        [found] = [
            x for x in get(harness, path).json()["planned"]["lines"] if x["item_id"] == ident
        ]
        return dict(found)

    linked, error = line(), get(harness, path).json()["planned"]["error_pct"]
    assert linked["status"] == "linked"
    assert error is not None
    with harness.services.factory.begin() as s:
        movement = s.get(m.Movement, linked["movement_id"])
        assert movement is not None
        if how == "internal":
            movement.category_id = s.scalars(
                select(m.Category.id).where(m.Category.system_key == "internal.own_assets")
            ).one()
            movement.category_source = m.CategorySource.MANUAL
        else:
            movement.type = MovementType.TRANSFER_OUT
    open_line = line()
    assert open_line["status"] in ("pending", "overdue")
    assert (open_line["actual"], open_line["link_id"]) == ("0.00", None)
    assert get(harness, path).json()["planned"]["error_pct"] != error
    # The occurrence can be linked to another movement: the dead link gives way.
    with harness.services.factory.begin() as s:
        old = s.get(m.Movement, linked["movement_id"])
        assert old is not None
        new = m.Movement(
            account_id=old.account_id,
            type=MovementType.WITHDRAWAL,
            trade_date=old.trade_date,
            seq=999,
            amount=old.amount,
            currency=old.currency,
            origin=m.MovementOrigin.MANUAL,
        )
        s.add(new)
        s.flush()
        new_id = new.id
    key = {"item_id": ident, "due": linked["due"], "movement_id": new_id}
    r = post(harness, "/forecast/links/apply", {"links": [key]})
    assert r.status_code == 200, r.text
    assert line()["movement_id"] == new_id


# ---------------------------------------------------------------- 5.11.2, drill-down

SYSTEM_KEYS = (
    "income.salary",
    "income.refunds",
    "expense.housing",
    "expense.housing.rent_mortgage",
    "expense.food",
    "expense.food.groceries",
    "expense.food.restaurants",
    "expense.transport",
    "expense.transport.fuel",
)


def _book_r(h: Harness) -> tuple[dict[str, int], dict[int, dict[int, Decimal]]]:
    """Book R of 5.11.2: returns (ids, holder -> account -> weight)."""
    assert len(SYSTEM_KEYS) == len(BOOK_CATS)
    parties = {key: name for name, key in KEYS.items()}
    with h.services.factory.begin() as s:
        inst = m.Institution(name="Bank")
        h1 = m.Holder(display_name="H1", sensor_slug="h1")
        h2 = m.Holder(display_name="H2", sensor_slug="h2")
        s.add_all([inst, h1, h2])
        s.flush()
        accounts = [
            m.Account(
                institution_id=inst.id,
                name=name,
                type=kind,
                currency="EUR",
                cash_tracking=True,
                counts_as_liquidity=liquid,
                track_cashflow=True,
            )
            for name, kind, liquid in (
                ("C", m.AccountType.CURRENT, True),
                ("T", m.AccountType.CREDIT_CARD, False),
            )
        ]
        s.add_all(accounts)
        s.flush()
        current, card = (a.id for a in accounts)
        for account, holder, share in ((current, h1, 50), (current, h2, 50), (card, h1, 100)):
            s.add(
                m.AccountHolder(account_id=account, holder_id=holder.id, share_pct=Decimal(share))
            )
        cats = [
            s.scalars(select(m.Category.id).where(m.Category.system_key == key)).one()
            for key in SYSTEM_KEYS
        ]
        for r in book():
            party = None if r.cp_key is None else parties[r.cp_key]
            s.add(
                m.Movement(
                    account_id=(current, card)[r.account_id - 1],
                    type=MovementType.CONTRIBUTION if r.amount > 0 else MovementType.WITHDRAWAL,
                    trade_date=r.on,
                    seq=r.movement_id,
                    amount=r.amount,
                    currency="EUR",
                    origin=m.MovementOrigin.MANUAL,
                    counterparty=None if party == "atm" else party,
                    description="ATM 1234" if party is None else None,
                    category_id=None if r.category_id is None else cats[r.category_id - 1],
                    category_source=None if r.category_id is None else m.CategorySource.MANUAL,
                )
            )
        ids = {"C": current, "T": card, "H1": h1.id, "H2": h2.id, "fuel": cats[-1]}
        weights = {
            h1.id: {current: Decimal("0.5"), card: Decimal(1)},
            h2.id: {current: Decimal("0.5")},
        }
    h.services.summary.invalidate()
    return ids, weights


def _figures(data: Any) -> list[tuple[str, str]]:
    """Every (value, href) pair of a report response."""
    out: list[tuple[str, str]] = []
    if isinstance(data, dict):
        for prefix in ("", "income_", "expense_"):
            value = data.get(f"{prefix}value" if not prefix else prefix[:-1])
            href = data.get(f"{prefix}href")
            if href and isinstance(value, str):
                out.append((value, href))
        for child in data.values():
            out += _figures(child)
    elif isinstance(data, list):
        for child in data:
            out += _figures(child)
    return out


def test_every_figure_of_the_example_is_the_sum_behind_its_link(harness: Harness) -> None:
    ids, weights = _book_r(harness)
    march = "period=month&ref=2025-03"
    queries = [
        f"/reports/breakdown.json?{march}",
        f"/reports/breakdown.json?{march}&holder={ids['H1']}",
        f"/reports/breakdown.json?{march}&holder={ids['H2']}",
        f"/reports/breakdown.json?{march}&account={ids['T']}",
        "/reports/breakdown.json?period=quarter&ref=2025-q1",
        f"/reports/flow.json?{march}",
        f"/reports/counterparties.json?{march}&side=expense",
        f"/reports/counterparties.json?{march}&side=income&holder={ids['H1']}",
        "/reports/heatmap.json?period=quarter&ref=2025-q1&side=expense",
        f"/reports/category/{ids['fuel']}.json?{march}&holder={ids['H1']}",
        f"/reports/savings-rate.json?end=2025-03&holder={ids['H2']}",
        "/reports/fixed-variable.json?end=2025-03",
    ]
    checked = with_holder = 0
    for query in queries:
        figures = _figures(get(harness, query).json())
        assert figures, query
        for value, href in figures:
            holder = dict(parse_qsl(urlsplit(href).query)).get("holder")
            listed = get(harness, href).json()
            assert listed["total"] == len(listed["items"]), href
            total = sum(
                (
                    Decimal(i["amount"])
                    * (Decimal(1) if holder is None else weights[int(holder)][i["account_id"]])
                    for i in listed["items"]
                ),
                Decimal(0),
            )
            assert abs(total) == abs(Decimal(value)), (query, href, value, total)
            checked += 1
            with_holder += holder is not None
    assert checked > 50
    assert with_holder > 10
    b = get(harness, queries[1]).json()
    assert (b["income"]["total"], b["expense"]["total"]) == ("1300.00", "851.50")


# ---------------------------------------------------------------- limits


def test_limits_of_the_report_filters(harness: Harness) -> None:
    for name, limit in (("account", 50), ("holder", 20), ("category", 200)):
        query = "&".join(f"{name}={n}" for n in range(1, limit + 2))
        r = get(harness, f"/reports/breakdown.json?{query}")
        assert r.status_code == 400, (name, r.text)
        inside = "&".join(f"{name}={n}" for n in range(1, limit + 1))
        other = get(harness, f"/reports/breakdown.json?{inside}")
        assert other.status_code == 200 or other.json()["error"] != r.json()["error"], name


def test_limits_of_the_series(harness: Harness) -> None:
    ids, _weights = _book_r(harness)
    for path, start, end in (
        ("/reports/heatmap.json?side=expense", "2023-01-01", "2025-01-31"),  # 25 months
        (f"/reports/category/{ids['fuel']}.json?x", "2015-01-31", "2025-02-01"),  # 122 months
    ):
        path = path.removesuffix("?x")
        joint = "&" if "?" in path else "?"
        r = get(harness, f"{path}{joint}period=range&from={start}&to={end}")
        assert (r.status_code, r.json()["error"]) == (400, "E_REPORT_RANGE"), (path, r.text)
