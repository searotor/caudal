"""`GET /instruments/{id}` (SPEC 10.1) and the shared period starts of the charts (8.4).

Today is 2026-06-22; every figure is invented and calculated by hand next to each case.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from app.auth.modes import Mode
from app.core.types import MovementType as T
from app.db import models as m
from app.db.models import MovementOrigin, PriceSourceKind
from tests.api.conftest import Harness, build_harness

TODAY = date(2026, 6, 22)
JSON = {"Accept": "application/json"}
D = Decimal
PRICES = [
    ("2025-06-20", "8.00"),
    ("2025-12-19", "9.00"),
    ("2025-12-31", "10.00"),
    ("2026-05-22", "11.50"),
    ("2026-06-22", "12.00"),
]


@pytest.fixture(params=[Mode.INGRESS, Mode.STANDALONE], ids=["ingress", "standalone"])
def h(request: pytest.FixtureRequest, tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", request.param, app_options={"today": lambda: TODAY})
    yield harness
    harness.services.engine.dispose()


def get(h: Harness, who: str, path: str) -> Any:
    return h.call(who, "GET", path, headers=JSON)


def seed(h: Harness, *, currency: str = "EUR", account_currency: str = "EUR") -> tuple[int, int]:
    """A fund account without cash and an instrument; returns their ids."""
    with h.services.factory.begin() as s:
        inst = m.Institution(name="Banco Inventado")
        s.add(inst)
        s.flush()
        acc = m.Account(
            institution_id=inst.id,
            name="Fondos",
            type=m.AccountType.FUND_ACCOUNT,
            currency=account_currency,
            cash_tracking=False,
            counts_as_liquidity=False,
            track_cashflow=False,
        )
        ins = m.Instrument(
            name="Fondo Inventado",
            kind="fund",
            asset_class="equity",
            currency=currency,
            isin="QZ0000000017",
        )
        s.add_all([acc, ins])
        s.flush()
        return acc.id, ins.id


def price(h: Harness, ins: int, rows: list[tuple[str, str]], currency: str = "EUR") -> None:
    with h.services.factory.begin() as s:
        for on, value in rows:
            s.add(
                m.Price(
                    instrument_id=ins,
                    on_date=date.fromisoformat(on),
                    price=D(value),
                    currency=currency,
                    source=PriceSourceKind.MANUAL,
                )
            )
    h.services.summary.invalidate()


def move(
    h: Harness,
    acc: int,
    ins: int,
    kind: T,
    on: str,
    amount: str,
    units: str | None = None,
    currency: str = "EUR",
    ratio: tuple[int, int] | None = None,
) -> None:
    with h.services.factory.begin() as s:
        s.add(
            m.Movement(
                account_id=acc,
                instrument_id=ins,
                type=kind,
                trade_date=date.fromisoformat(on),
                amount=D(amount),
                units=None if units is None else D(units),
                currency=currency,
                origin=MovementOrigin.MANUAL,
                split_from=None if ratio is None else ratio[0],
                split_to=None if ratio is None else ratio[1],
            )
        )
    h.services.summary.invalidate()


def pct(text: str | None) -> Decimal:
    assert text is not None
    return (D(text) * 100).quantize(D("0.01"))


def test_open_position_returns_and_price_changes(h: Harness) -> None:
    # 10 units bought on 2025-12-31 at 10.00 (cost 100.00), priced 12.00 today: value 120.00,
    # unrealised 20.00, TWR since the purchase and in the year 12/10 - 1 = 20 %.
    acc, ins = seed(h)
    price(h, ins, PRICES)
    move(h, acc, ins, T.BUY, "2025-12-31", "-100.00", "10")
    r = get(h, "viewer", f"/instruments/{ins}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["today"] == "2026-06-22" and body["base_currency"] == "EUR"
    assert body["foreign_currency"] is False and body["fx_error"] is None
    pos = body["position"]
    assert pos["open"] is True
    assert (D(pos["units"]), D(pos["value_base"]), D(pos["cost_base"])) == (D(10), D(120), D(100))
    assert D(pos["unrealized_base"]) == D(20)
    assert pos["flags"] == {"unpriced": False, "stale_price": False, "stale_fx": False}
    assert body["chart"] == {"enabled": True, "default_range": "1y"}
    ytd, year, since = (body["returns"][k] for k in ("ytd", "year", "since_start"))
    assert ytd["start"] == "2026-01-01" and year["start"] == "2025-06-23"
    assert since["start"] == "2025-12-31"
    for period in (ytd, since):
        assert abs(D(period["twr"]) - D("0.2")) < D("1e-20")
        assert D(period["gain"]) in (D(20), D(0) + D(20))
    assert ytd["twr_annualized"] is None  # 173 days < 365
    assert D(ytd["value_start"]) == D(100) and ytd["empty"] is False
    assert ytd["xirr_computable"] is True and D(ytd["xirr"]) > 0
    assert D(year["value_start"]) == D(0) and D(year["net_flows"]) == D(100)
    changes = {c["period"]: c for c in body["price_changes"]}
    assert [pct(changes[p]["change"]) for p in ("1m", "6m", "ytd", "1y")] == [
        D("4.35"),
        D("33.33"),
        D("20.00"),
        D("50.00"),
    ]
    assert (
        changes["6m"]["reference_on"] == "2025-12-19"
        and changes["6m"]["end_price"] == "12.00000000"
    )
    assert all(c["split_factor"] == "1" and c["reason"] is None for c in changes.values())


def test_split_adjusts_price_changes(h: Harness) -> None:
    acc, ins = seed(h)
    price(h, ins, [*PRICES[:3], ("2026-05-22", "5.75"), ("2026-06-22", "6.00")])
    move(h, acc, ins, T.BUY, "2025-12-31", "-100.00", "10")
    move(h, acc, ins, T.SPLIT, "2026-03-02", "0", ratio=(1, 2))
    body = get(h, "viewer", f"/instruments/{ins}").json()
    changes = {c["period"]: c for c in body["price_changes"]}
    assert changes["1m"]["split_factor"] == "1"
    assert changes["6m"]["split_factor"] == "0.5"
    assert [pct(changes[p]["change"]) for p in ("1m", "6m", "ytd", "1y")] == [
        D("4.35"),
        D("33.33"),
        D("20.00"),
        D("50.00"),
    ]
    assert D(body["position"]["units"]) == D(20) and D(body["position"]["value_base"]) == D(120)


def test_reference_too_old(h: Harness) -> None:
    _, ins = seed(h)
    price(h, ins, [("2025-06-10", "8.00"), *PRICES[1:]])
    changes = {
        c["period"]: c for c in get(h, "viewer", f"/instruments/{ins}").json()["price_changes"]
    }
    assert changes["1y"]["change"] is None and changes["1y"]["reason"] == "reference_too_old"
    assert pct(changes["ytd"]["change"]) == D("20.00")


def test_closed_position_still_shows_price_changes(h: Harness) -> None:
    # Bought 10 at 10.00, sold 10 at 11.50 on 2026-05-22: realised 15.00, nothing open.
    acc, ins = seed(h)
    price(h, ins, PRICES)
    move(h, acc, ins, T.BUY, "2025-12-31", "-100.00", "10")
    move(h, acc, ins, T.SELL, "2026-05-22", "115.00", "10")
    body = get(h, "viewer", f"/instruments/{ins}").json()
    assert body["position"] == {"open": False}
    assert body["chart"]["enabled"] is True
    assert body["returns"]["since_start"] is not None
    assert D(body["returns"]["since_start"]["realized"]) == D(15)
    assert [c["reason"] for c in body["price_changes"]] == [None] * 4


def test_watched_instrument_without_movements(h: Harness) -> None:
    _, ins = seed(h)
    price(h, ins, PRICES)
    body = get(h, "viewer", f"/instruments/{ins}").json()
    assert body["position"] == {"open": False}
    assert body["chart"]["enabled"] is False and body["movement_count"] == 0
    assert body["returns"]["since_start"] is None  # no first movement
    assert body["returns"]["ytd"]["empty"] is True and body["returns"]["year"]["empty"] is True
    assert pct(body["price_changes"][2]["change"]) == D("20.00")


def test_no_prices_uses_implicit_price(h: Harness) -> None:
    acc, ins = seed(h)
    move(h, acc, ins, T.BUY, "2026-06-01", "-100.00", "10")
    body = get(h, "viewer", f"/instruments/{ins}").json()
    assert [c["reason"] for c in body["price_changes"]] == ["no_price"] * 4
    assert all(c["change"] is None and c["end_on"] is None for c in body["price_changes"])
    pos = body["position"]
    assert pos["open"] is True and pos["flags"]["unpriced"] is True
    assert D(pos["value_base"]) == D(100)  # the implicit price of the purchase, 10.00


def test_no_reference_when_prices_are_recent(h: Harness) -> None:
    _, ins = seed(h)
    price(h, ins, PRICES[-1:])
    changes = get(h, "viewer", f"/instruments/{ins}").json()["price_changes"]
    assert [c["reason"] for c in changes] == ["no_reference"] * 4
    assert changes[0]["end_price"] == "12.00000000" and changes[0]["stale_end"] is False


def test_stale_end_flag(h: Harness) -> None:
    _, ins = seed(h)
    price(h, ins, PRICES[:4])  # last price a month old
    changes = get(h, "viewer", f"/instruments/{ins}").json()["price_changes"]
    assert all(c["stale_end"] for c in changes)


def test_foreign_currency_with_rates(h: Harness) -> None:
    # USD instrument in a USD account, base EUR; 1 EUR = 2 USD on every day: value 120 USD = 60 EUR.
    acc, ins = seed(h, currency="USD", account_currency="USD")
    price(h, ins, PRICES, "USD")
    with h.services.factory.begin() as s:
        for day in ("2025-12-01", "2026-06-22"):
            s.add(
                m.FxRate(
                    currency="USD",
                    on_date=date.fromisoformat(day),
                    per_eur=D(2),
                    source=m.FxSource.MANUAL,
                )
            )
    move(h, acc, ins, T.BUY, "2025-12-31", "-100.00", "10", "USD")
    body = get(h, "viewer", f"/instruments/{ins}").json()
    assert body["foreign_currency"] is True and body["fx_error"] is None
    assert D(body["position"]["value_base"]) == D(60)
    assert pct(body["price_changes"][2]["change"]) == D("20.00")  # in USD, no rate involved


def test_foreign_currency_without_rates_keeps_price_changes(h: Harness) -> None:
    acc, ins = seed(h, currency="USD", account_currency="USD")
    price(h, ins, PRICES, "USD")
    move(h, acc, ins, T.BUY, "2025-12-31", "-100.00", "10", "USD")
    r = get(h, "viewer", f"/instruments/{ins}")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["fx_error"]["code"] == "E_FX_MISSING"
    assert body["position"] == {"open": False} and body["positions"] == []
    assert body["returns"] == {"ytd": None, "year": None, "since_start": None}
    assert pct(body["price_changes"][3]["change"]) == D("50.00")
    assert body["foreign_currency"] is True


def test_levels_and_unknown_id(h: Harness) -> None:
    _, ins = seed(h)
    assert get(h, "guest", f"/instruments/{ins}").status_code == 403
    assert get(h, "anon", f"/instruments/{ins}").status_code in (401, 403)
    assert get(h, "admin", f"/instruments/{ins}").status_code == 200
    assert get(h, "viewer", "/instruments/99999").status_code == 404
    assert get(h, "guest", "/instruments/99999").status_code == 403


def test_series_uses_period_start(h: Harness) -> None:
    acc, ins = seed(h)
    price(h, ins, PRICES)
    move(h, acc, ins, T.BUY, "2025-12-31", "-100.00", "10")
    first = {
        "1m": "2026-05-23",
        "6m": "2025-12-22",
        "ytd": "2026-01-01",
        "1y": "2025-06-23",
        "5y": "2021-06-23",
        "all": "2025-12-31",
    }
    for span, start in first.items():
        r = get(h, "viewer", f"/charts/instrument/{ins}/series.json?range={span}")
        assert r.status_code == 200, r.text
        points = r.json()["points"]
        assert points[-1]["on"] == "2026-06-22"
        assert points[0]["on"] == start
    assert get(h, "viewer", f"/charts/instrument/{ins}/series.json?range=2y").status_code == 400
    assert get(h, "guest", f"/charts/instrument/{ins}/series.json").status_code == 403


def test_conflicting_splits_give_split_conflict(h: Harness) -> None:
    # two accounts record the same day with different proportions: the scale is unknown
    acc, ins = seed(h)
    price(h, ins, PRICES)
    with h.services.factory.begin() as s:
        other = m.Account(
            institution_id=1,
            name="Otro",
            type=m.AccountType.FUND_ACCOUNT,
            currency="EUR",
            cash_tracking=False,
            counts_as_liquidity=False,
            track_cashflow=False,
        )
        s.add(other)
        s.flush()
        other_id = other.id
    move(h, acc, ins, T.SPLIT, "2026-03-02", "0", ratio=(1, 2))
    move(h, other_id, ins, T.SPLIT, "2026-03-02", "0", ratio=(1, 3))
    r = get(h, "viewer", f"/instruments/{ins}")
    assert r.status_code == 200, r.text
    assert r.json()["calc_error"]["code"] == "E_SPLIT_INVALID"
    assert r.json()["position"] == {"open": False}
    changes = {c["period"]: c for c in r.json()["price_changes"]}
    assert changes["1m"]["reason"] is None
    for p in ("6m", "ytd", "1y"):
        assert changes[p]["change"] is None and changes[p]["reason"] == "split_conflict"


def test_position_totals_are_unknown_when_a_part_is_unknown() -> None:
    from types import SimpleNamespace

    from app.api.routes.masters import _position_view

    def holding(cost: str | None, unrealized: str | None) -> Any:
        return SimpleNamespace(
            instrument_id=1,
            units=D(1),
            value_base=D(10),
            cost_base=None if cost is None else D(cost),
            unrealized_base=None if unrealized is None else D(unrealized),
            flags=0,
        )

    whole = _position_view([holding("4", "6"), holding("3", "7")])
    assert whole["cost_base"] == D(7) and whole["unrealized_base"] == D(13)
    partial = _position_view([holding("4", "6"), holding(None, None)])
    assert partial["cost_base"] is None and partial["unrealized_base"] is None
    assert partial["value_base"] == D(20)
