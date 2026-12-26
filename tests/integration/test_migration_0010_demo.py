"""SPEC 13 row 8b, criteria 1 and 2: migration 0010 on the demo database, a preview made by
0.1.0.dev3 confirmed after it, and the demo imports compared with what dev3 wrote.

`DEV3_PREVIEW` and `DEV3_DEMO_GOLDEN` (tests/fixtures/grid_data.py) were produced by the code
of commit 25ebcab (0.1.0.dev3), not by the code under test. Invented data only.
"""

from __future__ import annotations

import copy
import csv
from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import select, text

from app.core.types import MovementType
from app.db import models as m
from app.db.engine import alembic_config
from app.imports.profile import ImportProfile
from app.imports.service import Importer
from app.imports.tmpfiles import TmpFiles
from tests.fixtures import grid_data
from tests.imports.service_support import ADMIN, InlineSandbox
from tests.integration.demo_golden import digest
from tests.integration.recon_world import Baseline, clone_database
from tests.integration.test_demo_imports import FILES, TODAY, World, _make_world, run_import

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
TABLES = ("movement", "import_batch", "import_row", "position_snapshot", "price", "account")


# Table and column names come from the database schema itself, never from outside.
def _contents(
    factory: object, columns: dict[str, list[str]]
) -> dict[str, list[tuple[object, ...]]]:
    with factory() as s:  # type: ignore[operator]
        out = {}
        for table, cols in columns.items():
            query = f"SELECT {', '.join(cols)} FROM {table}"  # noqa: S608
            out[table] = sorted((tuple(r) for r in s.execute(text(query))), key=repr)
        return out


def test_downgrade_and_upgrade_on_the_demo_and_an_older_preview(
    baseline: Baseline, tmp_path: Path
) -> None:
    factory = clone_database(baseline, tmp_path / "demo.db")
    engine = factory.kw["bind"]
    config = alembic_config(engine)
    command.downgrade(config, "0009")
    with engine.connect() as c:
        columns = {
            table: [str(r[1]) for r in c.execute(text(f"PRAGMA table_info({table})"))]
            for table in TABLES
        }
    before = _contents(factory, columns)
    assert before["movement"]

    # A preview as 0.1.0.dev3 left it in the database, at schema 0009.
    saved = copy.deepcopy(grid_data.DEV3_PREVIEW)
    profile = ImportProfile.from_yaml(saved["profile"])
    with factory.begin() as s:
        # the id only: the model has columns that schema 0009 does not have
        account_id = s.scalars(select(m.Account.id).where(m.Account.cash_tracking)).first()
        assert account_id is not None
        row = m.ImportProfile(
            name=profile.name, kind=m.ProfileKind.CASH, schema_version=1, yaml=profile.to_yaml(),
            sha256=profile.sha256(), status=m.ProfileStatus.VERIFIED,
        )  # fmt: skip
        s.add(row)
        s.flush()
        batch = {**saved["batch"], "profile_id": row.id, "account_id": account_id}
        del batch["id"]
        assert profile.sha256() == batch["profile_sha256"]
    with engine.begin() as c:
        names = ", ".join(batch)
        marks = ", ".join(f":{k}" for k in batch)
        insert_batch = f"INSERT INTO import_batch ({names}) VALUES ({marks}) RETURNING id"  # noqa: S608
        new_id = c.execute(text(insert_batch), batch).scalar_one()
        for stored in saved["rows"]:
            values = {**stored, "batch_id": new_id}
            names = ", ".join(values)
            marks = ", ".join(f":{k}" for k in values)
            c.execute(text(f"INSERT INTO import_row ({names}) VALUES ({marks})"), values)  # noqa: S608  # noqa: S608

    command.upgrade(config, "head")
    after = _contents(factory, columns)
    assert after["movement"] == before["movement"]
    assert after["price"] == before["price"]
    with engine.connect() as c:
        assert not c.execute(text("PRAGMA foreign_key_check")).all()
        assert c.execute(text("SELECT sum(edited_row) FROM movement")).scalar() == 0

    tmp = TmpFiles(tmp_path / "tmp")
    importer = Importer(factory, tmp, InlineSandbox(tmp_path / "tmp"), today=lambda: TODAY)
    result = importer.commit(new_id, ADMIN)
    assert result.movements == len(saved["rows"]) == 3
    with factory() as s:
        done = s.get(m.ImportBatch, new_id)
        assert done is not None
        assert done.status is m.BatchStatus.COMMITTED
        assert (done.grid_status, done.grid_version) == ("none", 0)
    command.downgrade(config, "0009")
    command.upgrade(config, "head")
    engine.dispose()


@pytest.fixture(scope="module")
def plain_world(tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    from tests.integration.demo_ledger import generate

    out = tmp_path_factory.mktemp("demo-golden")
    generate(out, 42)
    yield from _make_world(out, tmp_path_factory.mktemp("data-golden"))


# The demo profiles that `FILES` does not use; imported after it, into the same database.
OTHER_FILES: list[tuple[str, str, int | None]] = [
    ("fondos_gestora_efectivo.csv", "fondos_gestora_efectivo_csv.yaml", 4),
    ("extracto_deposito_efectivo.csv", "extracto_deposito_efectivo_csv.yaml", 3),
    ("operaciones_broker_efectivo.xlsx", "operaciones_broker_efectivo_xlsx.yaml", None),
    ("posiciones_2022-12-30_coste.xlsx", "posiciones_coste_xlsx.yaml", None),
]


def _check_transfer_values(world: World) -> None:
    """`transfer_value` is filled only for securities transfers that state an amount."""
    with (world.out / "fondos_gestora_operaciones.csv").open(encoding="utf-8", newline="") as f:
        stated = sorted(
            Decimal(r["Importe"].replace(".", "").replace(",", "."))
            for r in csv.DictReader(f, delimiter=";")
            if r["ISIN"] and r["Operación"].startswith("TRASPASO") and r["Importe"]
        )
    with world.factory() as s:
        rows = list(s.scalars(select(m.Movement).where(m.Movement.transfer_value.is_not(None))))
    assert stated
    assert sorted(abs(x.transfer_value or Decimal(0)) for x in rows) == stated
    for x in rows:
        assert x.type in (MovementType.TRANSFER_IN, MovementType.TRANSFER_OUT)
        assert x.instrument_id is not None


def test_the_demo_imports_write_what_dev3_wrote(plain_world: World) -> None:
    for name, profile, target, _real in FILES:
        run_import(plain_world, name, profile, target, real=False)
    assert digest(plain_world.factory) == grid_data.DEV3_DEMO_GOLDEN
    for name, profile, target in OTHER_FILES:
        run_import(plain_world, name, profile, target, real=False)
    used = {p for _n, p, _t, _r in FILES} | {p for _n, p, _t in OTHER_FILES}
    assert used == set(plain_world.profiles), "every demo profile is covered"
    assert digest(plain_world.factory) == grid_data.HEAD_DEMO_GOLDEN_ALL
    _check_transfer_values(plain_world)
