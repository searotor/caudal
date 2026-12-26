"""Invented assets, loans and index source responses (SPEC 7.6, 13 row 8c).

Standard library only and fully determined by the arguments: nothing here comes from a real
portfolio, property, loan or statistics office. The volume set (200 assets, 50 loans) serves
criterion 16; the responses imitate the format of each index source for tests without network.
"""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from typing import Any

LOANS = 50
ASSETS = 200


def month(first: date, k: int) -> date:
    """The first day of the month `k` months after `first`."""
    years, index = divmod(first.month - 1 + k, 12)
    return date(first.year + years, index + 1, 1)


def index_points(first: date = date(2016, 1, 1), count: int = 120) -> list[tuple[date, Decimal]]:
    return [(month(first, k), Decimal(100) + k) for k in range(count)]


def assets(count: int = ASSETS) -> list[dict[str, Any]]:
    return [
        {
            "name": f"Invented asset {i}",
            "acquired_on": date(2016, 3, 1),
            "acquisition_price": Decimal(100000 + i),
        }
        for i in range(count)
    ]


def loans(count: int = LOANS) -> list[dict[str, Any]]:
    return [
        {
            "name": f"Invented loan {i}",
            "principal": Decimal(100000 + i),
            "signed_on": date(2016, 3, 1),
            "first_payment_on": date(2016, 4, 1),
            "n_payments": 360,
            "initial_rate_pct": Decimal(3),
        }
        for i in range(count)
    ]


def ine_response(year: int, last: str = "102.5") -> bytes:
    def series(code: str, unit: int, value: str) -> dict[str, Any]:
        return {
            "COD": code,
            "Nombre": "Invented region. General. Index. ",
            "FK_Unidad": unit,
            "Data": [
                {"Anyo": year, "FK_Periodo": 19, "Valor": 100.0},
                {"Anyo": year, "FK_Periodo": 20, "Valor": float(value)},
            ],
        }

    return json.dumps([series("ABC1", 133, last), series("ABC2", 135, "1.0")]).encode()


def eurostat_response(year: int) -> bytes:
    ids = ["freq", "purchase", "unit", "geo", "time"]
    codes = [["Q"], ["TOTAL"], ["I15_Q"], ["XX", "YY"], [f"{year}-Q1", f"{year}-Q2"]]
    dimension = {
        name: {"category": {"index": {c: i for i, c in enumerate(found)}, "label": {}}}
        for name, found in zip(ids, codes, strict=True)
    }
    return json.dumps(
        {
            "class": "dataset",
            "id": ids,
            "size": [len(c) for c in codes],
            "dimension": dimension,
            "value": {"0": 100, "1": 101.5, "2": 90},
        }
    ).encode()


def fhfa_response(year: int) -> bytes:
    head = "hpi_type,hpi_flavor,frequency,level,place_name,place_id,yr,period,index_nsa,note\n"
    rows = [
        f"traditional,purchase-only,monthly,State,Invented,ZZ_1,{year},1,100.0,",
        f"traditional,purchase-only,monthly,State,Invented,ZZ_1,{year},2,101.0,",
        f"distress-free,purchase-only,monthly,State,Invented,ZZ_1,{year},1,999.0,",
        f"traditional,all-transactions,quarterly,State,Invented,ZZ,{year},2,50.0,",
    ]
    return (head + "\n".join(rows) + "\n").encode()
