"""Build a calculation `Ledger` from the demo ledger JSON (SPEC 13, phase 1, criterion 4).

No importer is involved: the JSON is already in Caudal's canonical model (demo/LEDGER_FORMAT.md).
All data is invented by demo/generate.py.
"""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.core.calc import MappingFxSeries, MappingPriceSeries, movement_order_key
from app.core.calc.model import AccountInfo, InstrumentInfo, Ledger, MovementRow
from app.core.types import MovementType

REPO = Path(__file__).resolve().parents[2]
GENERATOR = REPO / "demo" / "generate.py"


def generate(out: Path, seed: int) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run the demo generator into `out` and return (ledger, oracle) as parsed JSON."""
    subprocess.run(  # noqa: S603 - trusted: this interpreter and the repository's own script
        [sys.executable, str(GENERATOR), "--out", str(out), "--seed", str(seed)],
        check=True,
        capture_output=True,
    )
    ledger = json.loads((out / "ledger" / "demo-ledger.json").read_text("utf-8"))
    oracle = json.loads((out / "expected" / "oracle.json").read_text("utf-8"))
    return ledger, oracle


def _dec(value: str | None) -> Decimal | None:
    return None if value is None else Decimal(value)


def _date(value: str | None) -> date | None:
    return None if value is None else date.fromisoformat(value)


def movement_row(m: dict[str, Any]) -> MovementRow:
    return MovementRow(
        id=m["id"],
        account_id=m["account_id"],
        instrument_id=m["instrument_id"],
        type=MovementType(m["type"]),
        trade_date=date.fromisoformat(m["trade_date"]),
        seq=m["seq"],
        units=_dec(m["units"]),
        price=_dec(m["price"]),
        amount=Decimal(m["amount"]),
        currency=m["currency"],
        amount_base=_dec(m["amount_base"]),
        fee=_dec(m["fee"]),
        tax=_dec(m["tax"]),
        cost_override=_dec(m["cost_override"]),
        cash_account_id=m["cash_account_id"],
        transfer_peer_id=m["transfer_peer_id"],
        split_from=m.get("split_from"),
        split_to=m.get("split_to"),
    )


def build_ledger(data: dict[str, Any]) -> Ledger:
    accounts = {
        a["id"]: AccountInfo(
            id=a["id"],
            institution_id=a["institution_id"],
            type=a["type"],
            currency=a["currency"],
            cash_tracking=a["cash_tracking"],
            settlement_account_id=a["settlement_account_id"],
            shares={h["holder_id"]: Decimal(h["share_pct"]) for h in a["holders"]},
            counts_as_liquidity=a["counts_as_liquidity"],
            maturity_on=_date(a["maturity_on"]),
        )
        for a in data["accounts"]
    }
    instruments = {
        i["id"]: InstrumentInfo(i["id"], i["currency"], i["kind"], i["asset_class"])
        for i in data["instruments"]
    }
    movements = sorted((movement_row(m) for m in data["movements"]), key=movement_order_key)
    prices = MappingPriceSeries(
        {
            int(k): [(date.fromisoformat(d), Decimal(p)) for d, p in v]
            for k, v in data["prices"].items()
        }
    )
    fx = MappingFxSeries(
        data["base_currency"],
        {
            k: [(date.fromisoformat(d), Decimal(r)) for d, r in v]
            for k, v in data["fx_rates"].items()
        },
    )
    return Ledger(data["base_currency"], accounts, instruments, movements, prices, fx)
