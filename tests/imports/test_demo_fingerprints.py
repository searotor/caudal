"""What the import makes of every file of `demo/` is, byte for byte, what 1.0.2 made of it.

`demo_fingerprints.json` keeps, for each file, the hash of the whole preview, of the rows that the
commit stores in each table and of the duplicate keys (a different key would import again, twice,
what the user already has), and those of the same file imported once more: everything repeated.

A difference is a change of the result of an import. If it was decided beforehand, the file is
written again with ``WRITE_FINGERPRINTS=1`` and the reason goes in the commit.
Everything is invented (`demo/generate.py`, seed 42).
"""

from __future__ import annotations

import json
import os
from hashlib import sha256
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.db import models as m
from app.imports.types import ImportTarget, PreviewDecisions
from tests.golden.figures import plain
from tests.imports.pp_support import PpEnv, default_mapping
from tests.integration.test_demo_imports import ADMIN, FILES, World, _decisions, _make_world

pytest_plugins = ["tests.imports.pp_fixtures"]

STORED = Path(__file__).with_name("demo_fingerprints.json")
SHOWN = 3  # keys written out, to see at a glance whether they all changed
# file, profile, account: those of the integration test and the statements and positions of phase 4
DEMO = [(name, profile, target) for name, profile, target, _real in FILES] + [
    ("fondos_gestora_efectivo.csv", "fondos_gestora_efectivo_csv.yaml", 4),
    ("extracto_deposito_efectivo.csv", "extracto_deposito_efectivo_csv.yaml", 3),
    ("operaciones_broker_efectivo.xlsx", "operaciones_broker_efectivo_xlsx.yaml", 5),
    ("posiciones_2024-12-31.xlsx", "posiciones_xlsx.yaml", None),
    ("posiciones_2022-12-30.xlsx", "posiciones_xlsx.yaml", None),
    ("posiciones_2022-12-30_coste.xlsx", "posiciones_coste_xlsx.yaml", None),
]
TABLES = (
    m.Movement, m.MovementMatch, m.MovementMatchLeg, m.PositionSnapshot, m.DeclaredPosition,
    m.Price, m.AccountAlias, m.InstrumentAlias, m.ImportRow, m.ImportGridRow, m.ImportBatch,
)  # fmt: skip
PREVIEW_TABLES = (m.ImportRow, m.ImportGridRow)  # empty again after the commit
CLOCK = {"created_at", "updated_at", "committed_at", "rolled_back_at", "fetched_at"}


def _hash(value: Any) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:32]


def _tables(factory: Any, models: tuple[Any, ...] = TABLES) -> dict[str, dict[str, Any]]:
    """Rows and hash of every table an import writes, without the time of the clock."""
    out: dict[str, dict[str, Any]] = {}
    with factory() as session:
        for model in models:
            table = model.__table__
            columns = [c for c in table.columns if c.name not in CLOCK]
            rows = [
                plain(list(r))
                for r in session.execute(select(*columns).order_by(*table.primary_key.columns))
            ]
            out[table.name] = {"rows": len(rows), "hash": _hash(rows)}
    return out


def _keys(factory: Any) -> dict[str, Any]:
    with factory() as session:
        found = [
            [r.account_id, r.trade_date.isoformat(), r.dedupe_key]  # whole: `plain` cuts a hash
            for r in session.execute(
                select(m.Movement.account_id, m.Movement.trade_date, m.Movement.dedupe_key)
                .where(m.Movement.dedupe_key.is_not(None))
                .order_by(m.Movement.account_id, m.Movement.dedupe_key)
            )
        ]
    return {"rows": len(found), "hash": _hash(found), "first": [x[2][:16] for x in found[:SHOWN]]}


def _preview(preview: Any) -> dict[str, Any]:
    return {"counts": dict(preview.counts), "hash": _hash(plain(preview))}


def _import_all(world: World) -> dict[str, Any]:
    out: dict[str, Any] = {}
    importer = world.inline
    for name, profile, target in DEMO:
        data = (world.out / name).read_bytes()
        shown = importer.preview(
            data, world.profiles[profile], ImportTarget(account_id=target), ADMIN, file_name=name
        )
        first = {**_preview(shown), "tables": _tables(world.factory, PREVIEW_TABLES)}
        decided = importer.resolve(shown.batch_id, _decisions(world, shown), ADMIN)
        if decided.group_proposals or (
            decided.transfer_proposals and not decided.accepted_transfer_pairs
        ):
            decided = importer.resolve(shown.batch_id, _decisions(world, decided), ADMIN)
        if decided.needs_dedupe_ack:  # the positions with cost repeat those without it
            decided = importer.resolve(
                shown.batch_id, PreviewDecisions(acknowledge_dedupe=True), ADMIN
            )
        importer.commit(decided.batch_id, ADMIN, expected_sha256=decided.file_sha256)
        out[name] = {
            "preview": first,
            "decided": _preview(decided),
            "keys": _keys(world.factory),
            "tables": _tables(world.factory),
        }
    for name, profile, target in DEMO:  # the same file again
        data = (world.out / name).read_bytes()
        again = importer.preview(
            data, world.profiles[profile], ImportTarget(account_id=target), ADMIN, file_name=name
        )
        out[name]["again"] = _preview(again)
        importer.discard(again.batch_id, ADMIN)
    return out


def _import_pp(env: PpEnv, demo: Path) -> dict[str, Any]:
    data = (demo / "pp" / "demo-portfolio.xml").read_bytes()
    preview = env.preview(data)
    env.importer.commit(preview.batch_id, default_mapping(preview), ADMIN)
    return {
        "preview": _hash(plain(preview)),
        "keys": _keys(env.factory),
        "tables": _tables(env.factory),
        "again": _hash(plain(env.preview(data))),
    }


def _differences(old: Any, new: Any, path: str = "") -> list[str]:
    if isinstance(old, dict) and isinstance(new, dict):
        return [
            line
            for key in sorted(old.keys() | new.keys())
            for line in _differences(old.get(key), new.get(key), f"{path}/{key}")
        ]
    return [] if old == new else [f"{path}: {old} -> {new}"]


def test_every_demo_file_gives_the_stored_fingerprints(
    demo_dir: Path, tmp_path: Path, pp_env: PpEnv
) -> None:
    worlds = _make_world(demo_dir, tmp_path)
    found = _import_all(next(worlds))
    worlds.close()
    found["pp/demo-portfolio.xml"] = _import_pp(pp_env, demo_dir)
    if os.environ.get("WRITE_FINGERPRINTS") == "1":
        STORED.write_text(json.dumps(found, indent=1, sort_keys=True) + "\n", "utf-8")
    changed = _differences(json.loads(STORED.read_text("utf-8")), found)
    if changed:
        pytest.fail(f"{len(changed)} fingerprints changed\n" + "\n".join(changed[:20]))


def test_the_stored_fingerprints_find_every_repeated_row() -> None:
    """The second import of a file has no new row: the keys of the first were found."""
    stored = json.loads(STORED.read_text("utf-8"))
    names = {name for name, _profile, _target in DEMO}
    assert set(stored) == names | {"pp/demo-portfolio.xml"}
    for name, _profile, _target in DEMO:
        first, again = stored[name]["preview"]["counts"], stored[name]["again"]["counts"]
        assert again["error"] == 0
        if "precios" not in name:  # a price is replaced by itself: it has no duplicates
            assert again["ok"] == 0, name
            # the opening balance that the first import proposed is left out of the second
            assert again["duplicate"] + again["skipped"] >= first["ok"], name
