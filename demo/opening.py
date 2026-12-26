"""Initial-load fixture of the demo (SPEC 6.3, phase 4 criterion 5). Invented data only.

Everything here works on the canonical ledger dict (demo/LEDGER_FORMAT.md) and on the reference
oracle (demo/reference.py). Nothing imports app/.

- ``trim_ledger``: the bank part of the demo ledger without its movements before the cutoff. The
  kept movements keep their ids. Account 2 (AH01) is the exception: it keeps its last month of
  year 2 (its statement of that month was imported alone), so it has a movement on or before the
  cutoff and must not receive an opening position.
- ``opening_for_variant``: the opening adjustments of the accounts without movements on or before
  the cutoff (one cash line per account, one line per holding), and the final value and live FIFO
  cost at the end date after those adjustments plus the trimmed movements. Opening lines are
  modelled as unpaired ``transfer_in`` (securities, with ``cost_override``) and cash
  ``adjustment``, which is what the reference oracle models.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any

from reference import compute_oracle

CUTOFF = date(2022, 12, 30)  # last business day of year 2 (a weekday, so the quote exists)
TRIM_FROM = date(2023, 1, 1)  # first kept day for every account, except KEEP_FROM
KEEP_FROM: dict[int, date] = {2: date(2022, 12, 1)}  # AH01: its last month of year 2
BANK_ACCOUNT_IDS = (1, 2, 3, 4, 5, 6)  # 6: the credit card; its settlements pair with CC01
BANK_INSTRUMENT_IDS = tuple(range(1, 9))
CENTS = Decimal("0.01")
MONEY = Decimal("0.0001")
UNITS = Decimal("0.00000001")

Variant = dict[str, Any]


def _cents(value: Decimal) -> Decimal:
    return value.quantize(CENTS, rounding=ROUND_HALF_EVEN)


def _text(value: Decimal, places: int) -> str:
    step = Decimal(1).scaleb(-places)
    return format(value.quantize(step, rounding=ROUND_HALF_EVEN) + Decimal(0), "f")


def trim_ledger(full: dict[str, Any]) -> dict[str, Any]:
    """The bank part of the demo ledger, without the movements before the cutoff."""
    kept_accounts = set(BANK_ACCOUNT_IDS)
    kept = []
    for row in full["movements"]:
        account = row["account_id"]
        if account not in kept_accounts:
            continue
        first = KEEP_FROM.get(account, TRIM_FROM)
        if date.fromisoformat(row["trade_date"]) >= first:
            kept.append(row)
    kept_ids = {row["id"] for row in kept}
    for row in kept:
        peer = row["transfer_peer_id"]
        if peer is not None and peer not in kept_ids:
            raise ValueError(f"movement {row['id']} lost its transfer peer {peer}")
    accounts = [acc for acc in full["accounts"] if acc["id"] in kept_accounts]
    instruments = [ins for ins in full["instruments"] if ins["id"] in BANK_INSTRUMENT_IDS]
    institutions = {acc["institution_id"] for acc in accounts}
    return {
        "schema": 1,
        "description": "Invented demo ledger, trimmed for the initial load (not real data)",
        "seed": full["seed"],
        "base_currency": full["base_currency"],
        "period": {"start": TRIM_FROM.isoformat(), "end": full["period"]["end"]},
        "institutions": [i for i in full["institutions"] if i["id"] in institutions],
        "holders": full["holders"],
        "accounts": accounts,
        "instruments": instruments,
        "movements": kept,
        "prices": {
            key: rows for key, rows in full["prices"].items() if int(key) in BANK_INSTRUMENT_IDS
        },
        "fx_rates": {},
    }


def movements_on_or_before(trimmed: dict[str, Any], account: int, day: date) -> int:
    return sum(
        1
        for row in trimmed["movements"]
        if row["account_id"] == account and date.fromisoformat(row["trade_date"]) <= day
    )


def _opening_movements(
    trimmed: dict[str, Any],
    cash: dict[int, Decimal],
    holdings: list[dict[str, Any]],
    eligible: set[int],
    costs: dict[tuple[int, int], Decimal],
) -> list[dict[str, Any]]:
    first_id = max(row["id"] for row in trimmed["movements"]) + 1
    rows: list[dict[str, Any]] = []
    for account in sorted(cash):
        if account not in eligible or cash[account] == 0:
            continue
        rows.append(
            {
                "id": first_id + len(rows),
                "account_id": account,
                "instrument_id": None,
                "type": "adjustment",
                "trade_date": CUTOFF.isoformat(),
                "seq": 0,
                "units": None,
                "price": None,
                "amount": _text(cash[account], 4),
                "currency": "EUR",
                "amount_base": None,
                "fee": None,
                "tax": None,
                "cost_override": None,
                "cash_account_id": None,
                "transfer_peer_id": None,
                "description": "posición de apertura",
            }
        )
    for held in holdings:
        account = held["account_id"]
        if account not in eligible:
            continue
        key = (account, held["instrument_id"])
        rows.append(
            {
                "id": first_id + len(rows),
                "account_id": account,
                "instrument_id": held["instrument_id"],
                "type": "transfer_in",
                "trade_date": CUTOFF.isoformat(),
                "seq": 0,
                "units": held["units"],
                "price": held["price"],
                "amount": _text(Decimal(0), 4),
                "currency": "EUR",
                "amount_base": None,
                "fee": None,
                "tax": None,
                "cost_override": _text(costs[key], 4),
                "cash_account_id": None,
                "transfer_peer_id": None,
                "description": "posición de apertura",
            }
        )
    return rows


def _opening_lines(
    cash: dict[int, Decimal],
    holdings: list[dict[str, Any]],
    eligible: set[int],
    costs: dict[tuple[int, int], Decimal],
) -> list[dict[str, Any]]:
    lines: list[dict[str, Any]] = []
    for account in sorted(cash):
        if account in eligible and cash[account] != 0:
            lines.append(
                {
                    "account_id": account,
                    "kind": "cash",
                    "instrument_id": None,
                    "isin": None,
                    "units": None,
                    "price": None,
                    "value": None,
                    "cost": None,
                    "amount": _text(cash[account], 4),
                }
            )
    for held in holdings:
        account = held["account_id"]
        if account not in eligible:
            continue
        key = (account, held["instrument_id"])
        lines.append(
            {
                "account_id": account,
                "kind": "position",
                "instrument_id": held["instrument_id"],
                "isin": held["isin"],
                "units": held["units"],
                "price": held["price"],
                "value": _text(held["declared_value"], 4),
                "cost": _text(costs[key], 4),
                "amount": None,
            }
        )
    return sorted(lines, key=lambda r: (r["account_id"], r["kind"], r["instrument_id"] or 0))


def opening_for_variant(
    full: dict[str, Any],
    trimmed: dict[str, Any],
    *,
    with_cost: bool,
    isins: dict[int, str],
    as_of: date,
) -> Variant:
    """Opening lines of one variant and the final state they produce (reference oracle only).

    ``with_cost``: the cost is the FIFO cost declared at the cutoff (the file carries it, exact).
    Otherwise the cost is the declared market value at the cutoff (units x price, cents), which is
    what the application uses with W_OPENING_COST_ESTIMATED.
    """
    at_cutoff = compute_oracle(full, as_of=CUTOFF)
    cash = {int(row["account_id"]): Decimal(row["balance"]) for row in at_cutoff["cash"]}
    eligible = {
        account
        for account in BANK_ACCOUNT_IDS
        if movements_on_or_before(trimmed, account, CUTOFF) == 0
    }
    holdings: list[dict[str, Any]] = []
    costs: dict[tuple[int, int], Decimal] = {}
    for row in at_cutoff["holdings"]:
        if row["account_id"] not in BANK_ACCOUNT_IDS:
            continue
        if row["instrument_id"] not in BANK_INSTRUMENT_IDS:
            continue
        declared = _cents(Decimal(row["value"]))
        key = (row["account_id"], row["instrument_id"])
        costs[key] = Decimal(row["cost"]) if with_cost else declared
        holdings.append(
            {
                "account_id": row["account_id"],
                "instrument_id": row["instrument_id"],
                "isin": isins[row["instrument_id"]],
                "units": row["units"],
                "price": row["price"],
                "declared_value": declared,
            }
        )
    holdings.sort(key=lambda h: (h["account_id"], h["isin"]))
    opening_rows = _opening_movements(trimmed, cash, holdings, eligible, costs)
    augmented = dict(trimmed)
    augmented["movements"] = trimmed["movements"] + opening_rows
    final = compute_oracle(augmented, as_of=as_of)
    accounts_final = [
        {
            "account_id": row["account_id"],
            "cash": next(
                (c["balance"] for c in final["cash"] if c["account_id"] == row["account_id"]),
                None,
            ),
            "value": row["value"],
        }
        for row in final["account_values"]
        if row["account_id"] in BANK_ACCOUNT_IDS
    ]
    holdings_final = [
        {
            "account_id": row["account_id"],
            "instrument_id": row["instrument_id"],
            "isin": isins[row["instrument_id"]],
            "units": row["units"],
            "cost": row["cost"],
            "value": row["value"],
        }
        for row in final["holdings"]
        if row["account_id"] in BANK_ACCOUNT_IDS
    ]
    return {
        "cost_source": "file" if with_cost else "declared_value",
        "warning": None if with_cost else "W_OPENING_COST_ESTIMATED",
        "opening": _opening_lines(cash, holdings, eligible, costs),
        "final": {
            "accounts": sorted(accounts_final, key=lambda r: r["account_id"]),
            "holdings": holdings_final,
        },
    }


def build_opening_expected(
    full: dict[str, Any],
    trimmed: dict[str, Any],
    *,
    file_with_cost: str,
    profile_with_cost: str,
    file_without_cost: str,
    profile_without_cost: str,
    isins: dict[int, str],
    labels: dict[int, tuple[str, str]],
    as_of: date,
) -> dict[str, Any]:
    """The oracle file ``expected/opening_trimmed.json`` (format in demo/LEDGER_FORMAT.md)."""
    names = {account_id: label[1] for account_id, label in labels.items()}
    codes = {account_id: label[0] for account_id, label in labels.items()}
    accounts = [
        {
            "account_id": account,
            "code": codes[account],
            "sheet": names[account],
            "movements_on_or_before_cutoff": movements_on_or_before(trimmed, account, CUTOFF),
            "eligible": movements_on_or_before(trimmed, account, CUTOFF) == 0,
        }
        for account in BANK_ACCOUNT_IDS
    ]
    with_cost = opening_for_variant(full, trimmed, with_cost=True, isins=isins, as_of=as_of)
    without_cost = opening_for_variant(full, trimmed, with_cost=False, isins=isins, as_of=as_of)
    return {
        "schema": 1,
        "seed": full["seed"],
        "ledger": "ledger/demo-ledger-trimmed.json",
        "cutoff": CUTOFF.isoformat(),
        "as_of": as_of.isoformat(),
        "base_currency": full["base_currency"],
        "rule": "opening lines only for accounts with no movement on or before the cutoff",
        "accounts": accounts,
        "variants": {
            "con_coste": {
                "file": file_with_cost,
                "profile": profile_with_cost,
                **with_cost,
            },
            "sin_coste": {
                "file": file_without_cost,
                "profile": profile_without_cost,
                **without_cost,
            },
        },
    }
