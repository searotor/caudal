"""A comparable digest of what the demo imports wrote (SPEC 13 row 8b, criterion 2).

The golden file `DEV3_DEMO_GOLDEN` in `tests/fixtures/grid_data.py` holds this digest as the code of
0.1.0.dev3 (commit 25ebcab) produced it from the seed 42 demo, with the files and decisions of
`test_demo_imports`; it was not produced by the code under test.
The movement entry leaves the ids out (see `_without_ids`); it was recomputed that way with the
code before block T, after checking that code against the original golden.
`HEAD_DEMO_GOLDEN_ALL` is the same digest after the four demo profiles that golden does not use
have been imported too, as commit e5458e9 (before block T) wrote it. Invented data only.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

TABLES = ("movement", "position_snapshot", "declared_position", "price")
# Wall clock values, and the columns added by migrations 0010, 0011, 0019, 0021 and 0023.
EXCLUDED = frozenset(
    {"created_at", "updated_at", "fetched_at"}
    | {"edited_row", "transfer_value", "category_suggested", "accepted_bulk"}
    | {"note", "extraordinary", "budget_month"}
)


def _without_ids(values: list[dict[str, Any]], names: list[str]) -> list[str]:
    """Movement ids follow the insertion order, which is the order of the file since SPEC 6.8.4:
    a transfer peer is compared by its content and the ids themselves are left out."""
    content = {
        v["id"]: {k: x for k, x in v.items() if k not in ("id", "transfer_peer_id")} for v in values
    }
    for v in values:
        del v["id"]
        if v["transfer_peer_id"] is not None:
            v["transfer_peer_id"] = content[v["transfer_peer_id"]]
    return [n for n in names if n != "id"]


def digest(factory: sessionmaker[Session]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    with factory() as s:
        for table in TABLES:
            result = s.execute(text(f"SELECT * FROM {table}"))  # noqa: S608 - constant names
            names = [n for n in list(result.keys()) if n not in EXCLUDED]
            values = [{n: row._mapping[n] for n in names} for row in result]
            if table == "movement":
                names = _without_ids(values, names)
            rows = sorted(json.dumps(v, sort_keys=True, default=str) for v in values)
            out[table] = {
                "rows": len(rows),
                "columns": sorted(names),
                "sha256": hashlib.sha256("\n".join(rows).encode()).hexdigest(),
            }
    return out
