"""Hand-checked cases of the demo reference oracle (demo/reference.py).

The expected values are the worked examples of SPEC 5.2, 5.4, 5.5 and 5.6. The module is
loaded by path because demo/ is not a package; it never imports app/.
"""

from __future__ import annotations

import importlib.util
import sys
from datetime import date
from decimal import Decimal, localcontext
from pathlib import Path
from types import ModuleType

import pytest

REFERENCE = Path(__file__).resolve().parents[2] / "demo" / "reference.py"


def _load_reference() -> ModuleType:
    spec = importlib.util.spec_from_file_location("demo_reference", REFERENCE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ref = _load_reference()


def _account(ident: int, name: str, tracking: bool, settlement: int | None) -> dict[str, object]:
    return {
        "id": ident,
        "institution_id": 1,
        "name": name,
        "type": "current",
        "currency": "EUR",
        "cash_tracking": tracking,
        "settlement_account_id": settlement,
        "counts_as_liquidity": True,
        "maturity_on": None,
        "holders": [],
    }


def _movement(
    ident: int,
    account: int,
    instrument: int | None,
    kind: str,
    day: str,
    units: str | None,
    price: str | None,
    amount: str,
    peer: int | None = None,
) -> dict[str, object]:
    return {
        "id": ident,
        "account_id": account,
        "instrument_id": instrument,
        "type": kind,
        "trade_date": day,
        "seq": 0,
        "units": units,
        "price": price,
        "amount": amount,
        "currency": "EUR",
        "amount_base": None,
        "fee": None,
        "tax": None,
        "cost_override": None,
        "cash_account_id": None,
        "transfer_peer_id": peer,
        "description": "caso de prueba",
    }


def test_xirr_worked_example_of_spec_5_6() -> None:
    with localcontext() as ctx:
        ctx.prec = 50
        rate = ref._xirr(
            [
                (Decimal(0), Decimal(-1000)),
                (Decimal(1), Decimal(-1000)),
                (Decimal(2), Decimal(2310)),
            ]
        )
    assert rate is not None
    assert abs(rate - Decimal("0.10")) < Decimal("0.0000000001")


def test_twr_worked_example_of_spec_5_5() -> None:
    scope = ref._Scope("household", None)
    scope.values = {
        date(2024, 12, 31): Decimal(1000),
        date(2025, 1, 1): Decimal(1560),
        date(2025, 1, 2): Decimal(1340),
    }
    scope.flows = {
        date(2025, 1, 1): (Decimal(500), Decimal(0)),
        date(2025, 1, 2): (Decimal(0), Decimal(-200)),
    }
    with localcontext() as ctx:
        ctx.prec = 50
        twr = ref._twr(scope, date(2025, 1, 1), date(2025, 1, 2))
    assert ref._text(twr, ref.RATE) == "0.0266666667"


def _minimal_ledger(movements: list[dict[str, object]]) -> dict[str, object]:
    return {
        "schema": 1,
        "seed": 0,
        "base_currency": "EUR",
        "period": {"start": "2021-01-01", "end": "2025-12-31"},
        "institutions": [{"id": 1, "name": "Entidad de prueba", "country": None}],
        "holders": [],
        "accounts": [_account(1, "Cuenta de valores", False, None)],
        "instruments": [
            {
                "id": 1,
                "isin": "QZ0000000001",
                "ticker": None,
                "name": "Fondo A",
                "kind": "fund",
                "asset_class": "equity",
                "currency": "EUR",
            },
            {
                "id": 2,
                "isin": "QZ0000000002",
                "ticker": None,
                "name": "Fondo B",
                "kind": "fund",
                "asset_class": "equity",
                "currency": "EUR",
            },
        ],
        "movements": movements,
        "prices": {"1": [["2025-01-02", "10.00000000"]], "2": [["2025-01-02", "10.00000000"]]},
        "fx_rates": {},
    }


def test_fifo_worked_example_of_spec_5_4() -> None:
    def mv(
        ident: int,
        instrument: int,
        kind: str,
        day: str,
        units: str,
        price: str,
        amount: str,
        peer: int | None = None,
    ) -> dict[str, object]:
        raw = _movement(ident, 1, instrument, kind, day, units, price, amount, peer)
        raw["seq"] = 0
        return raw

    movements = [
        mv(1, 1, "buy", "2024-01-10", "100", "10", "-1000"),
        mv(2, 1, "buy", "2024-06-10", "50", "12", "-600"),
        mv(3, 1, "sell", "2025-02-03", "-30", "15", "450"),
        mv(4, 1, "transfer_out", "2025-03-03", "-90", "16", "0", peer=5),
        mv(5, 2, "transfer_in", "2025-03-03", "144", "10", "0", peer=4),
        mv(6, 2, "sell", "2025-05-02", "-120", "11", "1320"),
    ]
    with localcontext() as ctx:
        ctx.prec = 50
        book = ref._Book(_minimal_ledger(movements))
        fifo = ref._run_fifo(book, book.movements)
    assert fifo.realized[3] == Decimal("150")
    assert fifo.realized[6] == Decimal("560")
    remaining_a = [(lot.units, lot.cost) for lot in fifo.lots[(1, 1)]]
    remaining_b = [(lot.units, lot.cost) for lot in fifo.lots[(1, 2)]]
    assert remaining_a == [(Decimal(30), Decimal("360"))]
    assert remaining_b == [(Decimal("24"), Decimal("180"))]


def test_settlement_purchase_worked_example_of_spec_5_2() -> None:
    ledger = {
        "schema": 1,
        "seed": 0,
        "base_currency": "EUR",
        "period": {"start": "2024-01-01", "end": "2024-01-02"},
        "institutions": [{"id": 1, "name": "Entidad de prueba", "country": None}],
        "holders": [],
        "accounts": [
            _account(1, "Cuenta caja", True, None),
            _account(2, "Cuenta valores", False, 1),
        ],
        "instruments": [
            {
                "id": 1,
                "isin": "QZ0000000000",
                "ticker": None,
                "name": "ETF de prueba",
                "kind": "etf",
                "asset_class": "equity",
                "currency": "EUR",
            }
        ],
        "movements": [
            _movement(1, 1, None, "adjustment", "2023-12-31", None, None, "1000.0000"),
            _movement(2, 2, 1, "buy", "2024-01-02", "10.00000000", "50.00000000", "-500.0000"),
        ],
        "prices": {"1": [["2024-01-02", "51.00000000"]]},
        "fx_rates": {},
    }
    oracle = ref.compute_oracle(ledger)
    twr = {
        (row["scope"]["kind"], row["scope"]["ref"], row["period"]): row["twr"]
        for row in oracle["performance"]
    }
    assert twr[("household", None, "full")] == "0.0100000000"
    assert twr[("account", 1, "full")] == "0.0000000000"
    assert twr[("account", 2, "full")] == "0.0200000000"
    assert twr[("instrument", 1, "full")] == "0.0200000000"


def test_custody_fee_outside_is_a_flow_through_r_a() -> None:
    """SPEC 5.2: a fee charged outside an account without cash enters as a flow and is lost."""
    ledger = {
        "schema": 1,
        "seed": 0,
        "base_currency": "EUR",
        "period": {"start": "2025-01-01", "end": "2025-01-03"},
        "institutions": [{"id": 1, "name": "Entidad de prueba", "country": None}],
        "holders": [],
        "accounts": [
            {
                "id": 1,
                "institution_id": 1,
                "name": "Fondos sin caja",
                "type": "fund_account",
                "currency": "EUR",
                "cash_tracking": False,
                "settlement_account_id": None,
                "counts_as_liquidity": False,
                "maturity_on": None,
                "holders": [],
            }
        ],
        "instruments": [
            {
                "id": 1,
                "isin": "QZ0000000001",
                "ticker": None,
                "name": "Fondo de prueba",
                "kind": "fund",
                "asset_class": "equity",
                "currency": "EUR",
            }
        ],
        "movements": [
            _movement(1, 1, 1, "buy", "2025-01-02", "10.00000000", "10.00000000", "-100.0000"),
            _movement(2, 1, None, "fee", "2025-01-03", None, None, "-1.0000"),
        ],
        "prices": {"1": [["2025-01-02", "10.00000000"], ["2025-01-03", "10.00000000"]]},
        "fx_rates": {},
    }
    oracle = ref.compute_oracle(ledger)
    household = next(
        row
        for row in oracle["performance"]
        if row["scope"]["kind"] == "household" and row["period"] == "full"
    )
    # r(02) = 0 (buy from outside); r(03) = (100 - 100 - 1) / (100 + 1) = -1/101.
    assert household["twr"] == "-0.0099009901"
    assert household["net_flows"] == "101.0000"
    assert household["gain"] == "-1.0000"
    assert household["fees"] == "1.0000"


def test_transfer_in_transit_is_counted_in_the_destination() -> None:
    """SPEC 5.2-5.3: the value of a transfer in transit belongs to the destination from the exit."""
    ledger = {
        "schema": 1,
        "seed": 0,
        "base_currency": "EUR",
        "period": {"start": "2025-01-01", "end": "2025-01-04"},
        "institutions": [{"id": 1, "name": "Entidad de prueba", "country": None}],
        "holders": [],
        "accounts": [_account(1, "Origen", True, None), _account(2, "Destino", True, None)],
        "instruments": [],
        "movements": [
            _movement(1, 1, None, "adjustment", "2024-12-31", None, None, "1000.0000"),
            _movement(2, 1, None, "transfer_out", "2025-01-02", None, None, "-300.0000", peer=3),
            _movement(3, 2, None, "transfer_in", "2025-01-04", None, None, "300.0000", peer=2),
        ],
        "prices": {},
        "fx_rates": {},
    }
    book = ref._Book(ledger)
    book.check_pairs()
    origin, destination = ref._Scope("account", 1), ref._Scope("account", 2)
    with localcontext() as ctx:
        ctx.prec = 50
        ref._daily(
            book, book.movements, [origin, destination], date(2024, 12, 31), date(2025, 1, 4)
        )
    assert origin.values[date(2025, 1, 2)] == Decimal(700)
    assert destination.values[date(2025, 1, 2)] == Decimal(300)  # in transit
    assert destination.values[date(2025, 1, 3)] == Decimal(300)  # still in transit
    assert destination.values[date(2025, 1, 4)] == Decimal(300)  # arrived as cash
    assert destination.flows[date(2025, 1, 2)] == (Decimal(300), Decimal(0))
    assert origin.flows[date(2025, 1, 2)] == (Decimal(0), Decimal(-300))


# --------------------------------------------------------------------------- splits (phase 3)


def _split(
    ident: int, account: int, instrument: int, day: str, old: int, new: int
) -> dict[str, object]:
    row = _movement(ident, account, instrument, "split", day, None, None, "0.0000")
    row["split_from"], row["split_to"] = old, new
    return row


def _split_ledger(movements: list[dict[str, object]], prices: list[list[str]]) -> dict[str, object]:
    return {
        "schema": 1,
        "seed": 0,
        "base_currency": "EUR",
        "period": {"start": "2024-01-01", "end": "2024-12-31"},
        "institutions": [{"id": 1, "name": "Entidad de prueba", "country": None}],
        "holders": [],
        "accounts": [_account(1, "Fondos sin caja", False, None)],
        "instruments": [
            {
                "id": 1,
                "isin": "QZ0000000017",
                "ticker": None,
                "name": "Fondo de prueba",
                "kind": "fund",
                "asset_class": "equity",
                "currency": "EUR",
            }
        ],
        "movements": movements,
        "prices": {"1": prices},
        "fx_rates": {},
    }


def test_split_1_to_10_and_fifo_sale_in_the_oracle() -> None:
    """SPEC 5.4 example: 100 u / 1 000.00 and 50 u / 600.00; split 1:10 on Monday 09-02 (no
    price that day: Friday's 15.00 becomes 1.50); sell 1 200 u at 1.50 = 1 800.00 on 10-01:
    cost 1 000.00 + 600 x 200 / 500 = 1 240.00, realized 560.00; left 300 u / 360.00."""
    ledger = _split_ledger(
        [
            _movement(1, 1, 1, "buy", "2024-01-10", "100.00000000", None, "-1000.0000"),
            _movement(2, 1, 1, "buy", "2024-06-10", "50.00000000", None, "-600.0000"),
            _split(3, 1, 1, "2024-09-02", 1, 10),
            _movement(4, 1, 1, "sell", "2024-10-01", "-1200.00000000", None, "1800.0000"),
        ],
        [
            ["2024-01-10", "10.00000000"],
            ["2024-06-10", "12.00000000"],
            ["2024-08-30", "15.00000000"],
            ["2024-10-01", "1.50000000"],
        ],
    )
    oracle = ref.compute_oracle(ledger)
    [holding] = oracle["holdings"]
    assert (holding["units"], holding["cost"], holding["value"]) == (
        "300.00000000",
        "360.0000",
        "450.0000",
    )
    full = next(
        row
        for row in oracle["performance"]
        if row["scope"]["kind"] == "household" and row["period"] == "full"
    )
    assert full["realized"] == "560.0000"
    # Split window: V(08-31) = 150 x 15 = 2 250 = V(09-02) = 1 500 x 1.50, no flows.
    split_window = ref.compute_oracle(ledger, as_of=date(2024, 9, 2))
    [h] = split_window["holdings"]
    assert (h["units"], h["price"], h["value"]) == ("1500.00000000", "1.50000000", "2250.0000")


def test_reverse_split_3_to_1_cumulative_rounding_in_the_oracle() -> None:
    """Three lots of 100 u; split 3:1 -> 33.33333333 + 33.33333334 + 33.33333333 = 100 u."""
    ledger = _split_ledger(
        [
            _movement(1, 1, 1, "buy", "2024-01-02", "100.00000000", None, "-10.0000"),
            _movement(2, 1, 1, "buy", "2024-01-03", "100.00000000", None, "-20.0000"),
            _movement(3, 1, 1, "buy", "2024-01-04", "100.00000000", None, "-30.0000"),
            _split(4, 1, 1, "2024-02-01", 3, 1),
        ],
        [["2024-01-02", "0.10000000"], ["2024-02-01", "0.60000000"]],
    )
    with localcontext() as ctx:
        ctx.prec = ref.PRECISION
        book = ref._Book(ledger)
        fifo = ref._run_fifo(book, book.movements)
    lots = fifo.lots[(1, 1)]
    assert [str(x.units) for x in lots] == ["33.33333333", "33.33333334", "33.33333333"]
    assert [x.cost for x in lots] == [Decimal("10"), Decimal("20"), Decimal("30")]
    [holding] = ref.compute_oracle(ledger)["holdings"]
    assert (holding["units"], holding["cost"]) == ("100.00000000", "60.0000")


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"split_from": 2, "split_to": 2}, "1:1"),
        ({"split_from": 0}, "1..1000000"),
        ({"split_to": None}, "1..1000000"),
        ({"units": "1.00000000"}, "no units"),
        ({"amount": "1.0000"}, "no units"),
    ],
)
def test_invalid_split_is_rejected_by_the_oracle(change: dict[str, object], message: str) -> None:
    row = _split(2, 1, 1, "2024-02-01", 1, 10)
    row.update(change)
    ledger = _split_ledger(
        [_movement(1, 1, 1, "buy", "2024-01-02", "1.00000000", None, "-1.0000"), row],
        [["2024-01-02", "1.00000000"]],
    )
    with pytest.raises(ref.OracleError, match=message):
        ref.compute_oracle(ledger)


def test_split_without_units_is_rejected_by_the_oracle() -> None:
    ledger = _split_ledger([_split(1, 1, 1, "2024-02-01", 1, 10)], [["2024-01-02", "1.00000000"]])
    with pytest.raises(ref.OracleError, match="without units"):
        ref.compute_oracle(ledger)


def test_ratio_on_another_type_is_rejected_by_the_oracle() -> None:
    row = _movement(1, 1, 1, "buy", "2024-01-02", "1.00000000", None, "-1.0000")
    row["split_to"] = 2
    with pytest.raises(ref.OracleError, match="not a split"):
        ref.compute_oracle(_split_ledger([row], [["2024-01-02", "1.00000000"]]))
