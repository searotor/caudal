"""What the import makes of every file of `demo/` is, byte for byte, what 1.0.2 made of it.

`STORED` keeps, for each file, the hash of the preview and of its stored rows, of the preview with
the decisions taken, of the duplicate keys (a different key would import again, twice, what the
user already has), of every table after the commit, and of the preview of the same file once more:
everything repeated.

A difference is a change of the result of an import. Only one that was decided beforehand changes
`STORED`, and the reason goes in the commit. Everything is invented (`demo/generate.py`, seed 42).
"""

from __future__ import annotations

import json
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
# the fingerprints are of 1.0.2, and an import never fills these columns
ADDED_IN_1_1 = {"note", "extraordinary", "budget_month"}
# fields of the preview that 1.0.2 did not have, empty except from the screen of an instrument
ADDED_TO_PREVIEW = {"price_instrument_id": None, "price_common_days": 0, "price_apart_days": 0}

# counts, first preview, after the decisions, keys, tables, counts and hash of the second preview
# (counts: ok, duplicate, skipped, ignored, error)
STORED: dict[str, tuple[Any, ...]] = {
    "banco_cuenta_corriente.csv": (
        (422, 0, 0, 0, 0),
        "e4a840fe34bcada5",
        "c13bcaa1dedd5d5f",
        "cafd14de7f088779",
        "91d49145fe2b5967",
        (0, 421, 1, 0, 0),
        "277f361c58793f26",
    ),
    "banco_cuenta_ahorro.csv": (
        (121, 0, 0, 0, 0),
        "1120ef07bdeba86d",
        "a4c11ac8e7bc37a1",
        "8f176bdbeef59fa1",
        "00113048279b6a49",
        (0, 120, 1, 0, 0),
        "4d72be3e3f185a0d",
    ),
    "tarjeta_credito_extracto.csv": (
        (430, 0, 0, 0, 0),
        "cecf6e5a7fc55e45",
        "7a63583181c5e637",
        "40648044b96ac16d",
        "1c087f620fd79605",
        (0, 429, 1, 0, 0),
        "8d3a8406d4fdc838",
    ),
    "extracto_deposito.xlsx": (
        (3, 0, 0, 0, 0),
        "c05bcf97c7b944a3",
        "3cfb25eaf0fe1b4e",
        "4e38b3e45c81066e",
        "2030f5e65635d8fe",
        (0, 3, 0, 0, 0),
        "886384e2645f1fa7",
    ),
    "fondos_gestora_operaciones.csv": (
        (223, 0, 0, 0, 0),
        "09dda9791eac0a7f",
        "d60e68bea7e6c35e",
        "94f67639721a57d9",
        "b7becf74cf47de3d",
        (0, 223, 0, 0, 0),
        "176e2a576db3b64b",
    ),
    "operaciones_broker.xls": (
        (199, 0, 5, 1, 0),
        "bf77589b3dac7fed",
        "59de7db5323c23a2",
        "f5f2dc6e0a996bee",
        "e27a778ca2dba640",
        (0, 199, 5, 1, 0),
        "c1db22365b43c071",
    ),
    "posiciones_2025-12-31.xlsx": (
        (14, 0, 0, 0, 0),
        "fea7f1e86c564b8e",
        "6d345cce06b9a3b8",
        "f5f2dc6e0a996bee",
        "cea50e5dc68c900e",
        (0, 14, 0, 0, 0),
        "886ff7905fca98be",
    ),
    "precios_historicos.xls": (
        (10310, 0, 50, 72, 0),
        "e337cfd6f5deb84a",
        "ec1e55cd59eca71f",
        "f5f2dc6e0a996bee",
        "f53f68717c75b602",
        (10310, 0, 50, 72, 0),
        "f1aae13a720e7aaa",
    ),
    "fondos_gestora_efectivo.csv": (
        (0, 0, 0, 221, 0),
        "a597aacab4dbb784",
        "9b50099f0e23a85d",
        "f5f2dc6e0a996bee",
        "40bf3e62b54bc60e",
        (0, 0, 0, 221, 0),
        "2c42c2943bfe35f1",
    ),
    "extracto_deposito_efectivo.csv": (
        (0, 0, 0, 3, 0),
        "d2ecb427797000da",
        "068eb00c1cfb892a",
        "f5f2dc6e0a996bee",
        "015f2304485e47ad",
        (0, 0, 0, 3, 0),
        "a3e6e9d787a25f37",
    ),
    "operaciones_broker_efectivo.xlsx": (
        (0, 0, 0, 199, 0),
        "33737572781a5d89",
        "7ec5aac9a73afed3",
        "f5f2dc6e0a996bee",
        "ba4228103df84b97",
        (0, 0, 0, 199, 0),
        "54a8466638273ff1",
    ),
    "posiciones_2024-12-31.xlsx": (
        (14, 0, 0, 0, 0),
        "bc95c97366b69738",
        "607188b8497a033c",
        "f5f2dc6e0a996bee",
        "5fc2884679df2c66",
        (0, 14, 0, 0, 0),
        "ca5fd236114f0f71",
    ),
    "posiciones_2022-12-30.xlsx": (
        (14, 0, 0, 0, 0),
        "6ba1d6ff9a694d7c",
        "655b8ece5dc99f10",
        "f5f2dc6e0a996bee",
        "40afd2e520e44783",
        (0, 14, 0, 0, 0),
        "38c7117bb6cc695c",
    ),
    "posiciones_2022-12-30_coste.xlsx": (
        (14, 0, 0, 0, 0),
        "37613210b126723c",
        "dce17a74ffe56814",
        "f5f2dc6e0a996bee",
        "3c4f292cd0f8ffba",
        (0, 14, 0, 0, 0),
        "f0915bedf64b6648",
    ),
}
# preview, keys, tables, second preview
STORED_PP = ("a65b6d580c2b616b", "e25964de18aef8d6", "45d954a4513ab818", "cfbe9c1c9c5ff040")


def _hash(value: Any) -> str:
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def _preview(preview: Any) -> Any:
    out = plain(preview)
    for name, empty in ADDED_TO_PREVIEW.items():
        if name in out:  # not in the preview of Portfolio Performance
            assert out.pop(name) == empty
    return out


def _tables(factory: Any, models: tuple[Any, ...] = TABLES) -> dict[str, Any]:
    """Every row of the tables an import writes, without the time of the clock."""
    out: dict[str, Any] = {}
    with factory() as session:
        for model in models:
            table = model.__table__
            columns = [c for c in table.columns if c.name not in CLOCK | ADDED_IN_1_1]
            found = session.execute(select(*columns).order_by(*table.primary_key.columns))
            out[table.name] = [plain(list(r)) for r in found]
    return out


def _keys(factory: Any) -> str:
    query = (
        select(m.Movement.account_id, m.Movement.trade_date, m.Movement.dedupe_key)
        .where(m.Movement.dedupe_key.is_not(None))
        .order_by(m.Movement.account_id, m.Movement.dedupe_key)
    )
    with factory() as session:  # the whole key: `plain` cuts a hash
        return _hash(
            [[r.account_id, r.trade_date.isoformat(), r.dedupe_key] for r in session.execute(query)]
        )


def _counts(preview: Any) -> tuple[int, ...]:
    return tuple(preview.counts[k] for k in ("ok", "duplicate", "skipped", "ignored", "error"))


def _import_all(world: World) -> dict[str, tuple[Any, ...]]:
    importer = world.inline

    def upload(name: str, profile: str, target: int | None) -> Any:
        return importer.preview(
            (world.out / name).read_bytes(), world.profiles[profile],
            ImportTarget(account_id=target), ADMIN, file_name=name,
        )  # fmt: skip

    out: dict[str, tuple[Any, ...]] = {}
    for name, profile, target in DEMO:
        shown = upload(name, profile, target)
        first = _hash([_preview(shown), _tables(world.factory, PREVIEW_TABLES)])
        decided = importer.resolve(shown.batch_id, _decisions(world, shown), ADMIN)
        if decided.group_proposals or (
            decided.transfer_proposals and not decided.accepted_transfer_pairs
        ):
            decided = importer.resolve(shown.batch_id, _decisions(world, decided), ADMIN)
        if decided.needs_dedupe_ack:  # the positions with cost repeat those without it
            answer = PreviewDecisions(acknowledge_dedupe=True)
            decided = importer.resolve(shown.batch_id, answer, ADMIN)
        importer.commit(decided.batch_id, ADMIN, expected_sha256=decided.file_sha256)
        out[name] = (
            _counts(shown), first, _hash(_preview(decided)), _keys(world.factory),
            _hash(_tables(world.factory)),
        )  # fmt: skip
    for name, profile, target in DEMO:  # the same file again
        again = upload(name, profile, target)
        out[name] += (_counts(again), _hash(_preview(again)))
        importer.discard(again.batch_id, ADMIN)
    return out


def _import_pp(env: PpEnv, demo: Path) -> tuple[Any, ...]:
    data = (demo / "pp" / "demo-portfolio.xml").read_bytes()
    preview = env.preview(data)
    first = _hash([_preview(preview), _tables(env.factory, PREVIEW_TABLES)])
    env.importer.commit(preview.batch_id, default_mapping(preview), ADMIN)
    stored = (_keys(env.factory), _hash(_tables(env.factory)))
    return (first, *stored, _hash(plain(env.preview(data))))


def test_every_demo_file_gives_the_stored_fingerprints(
    demo_dir: Path, tmp_path: Path, pp_env: PpEnv
) -> None:
    worlds = _make_world(demo_dir, tmp_path)
    found = _import_all(next(worlds))
    worlds.close()
    assert found == STORED
    assert _import_pp(pp_env, demo_dir) == STORED_PP


@pytest.mark.parametrize("name", [name for name, _p, _t in DEMO if "precios" not in name])
def test_the_second_import_of_a_file_finds_every_row(name: str) -> None:
    """With the stored counts: ok, duplicate, skipped, ignored, error. (A price is replaced by
    itself: it has no duplicates.)"""
    first, again = STORED[name][0], STORED[name][5]
    assert again[0] == again[4] == 0
    # the opening balance that the first import proposed is left out of the second
    assert again[1] + again[2] >= first[0]
