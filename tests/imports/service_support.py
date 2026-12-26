"""Support for the import service tests: database, importer, invented files and profiles."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import Actor, Role
from app.db import models as m
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.imports.interpret import GridJob, Interpretation, interpret_job
from app.imports.profile import ImportProfile
from app.imports.readers import read_workbook
from app.imports.service import Importer
from app.imports.tmpfiles import TmpFiles
from app.imports.types import FileOptions, FileType, Limits, TmpFile, Workbook

ADMIN = Actor(kind="user", id="1", role=Role.ADMIN)
VIEWER = Actor(kind="user", id="2", role=Role.VIEWER)
TODAY = date(2026, 12, 20)


class InlineSandbox:
    """Reads in-process: same readers as the child process, without the spawn cost."""

    def __init__(self, tmp_dir: Path) -> None:
        self.tmp_dir = tmp_dir

    def run(
        self, tmp_path: TmpFile, file_type: FileType, options: FileOptions, limits: Limits
    ) -> Workbook:
        data = (self.tmp_dir / tmp_path.token).read_bytes()
        return read_workbook(data, file_type, options, limits)

    def run_grid(self, job: GridJob, limits: Limits) -> Interpretation:
        return interpret_job(job)


@dataclass
class Env:
    engine: Engine
    factory: sessionmaker[Session]
    tmp: TmpFiles
    importer: Importer
    tmp_dir: Path

    def leftovers(self) -> list[str]:
        return sorted(p.name for p in self.tmp_dir.iterdir()) if self.tmp_dir.exists() else []


def make_env(tmp_path: Path) -> Iterator[Env]:
    engine = create_db_engine(tmp_path / "caudal.db")
    upgrade_to_head(engine)
    factory = make_session_factory(engine)
    tmp_dir = tmp_path / "tmp"
    tmp = TmpFiles(tmp_dir)
    importer = Importer(factory, tmp, InlineSandbox(tmp_dir), today=lambda: TODAY)
    yield Env(engine, factory, tmp, importer, tmp_dir)
    engine.dispose()


def add_profile(env: Env, text: str, *, verified: bool = True, name_suffix: str = "") -> int:
    profile = ImportProfile.from_yaml(text)
    with env.factory.begin() as s:
        row = m.ImportProfile(
            name=profile.name + name_suffix,
            kind=m.ProfileKind(profile.kind),
            schema_version=1,
            yaml=profile.to_yaml(),
            sha256=profile.sha256(),
            status=m.ProfileStatus.VERIFIED if verified else m.ProfileStatus.UNVERIFIED,
        )
        s.add(row)
        s.flush()
        return row.id


def seed(env: Env) -> dict[str, int]:
    """One institution, a current account with cash, a brokerage without cash, two funds."""
    with env.factory.begin() as s:
        inst = m.Institution(name="Test Bank")
        s.add(inst)
        s.flush()
        cash = m.Account(
            institution_id=inst.id, name="Cash", type=m.AccountType.CURRENT, currency="EUR",
            cash_tracking=True, counts_as_liquidity=True,
        )  # fmt: skip
        funds = m.Account(
            institution_id=inst.id, name="Funds", type=m.AccountType.FUND_ACCOUNT,
            currency="EUR", cash_tracking=False, counts_as_liquidity=False,
        )  # fmt: skip
        s.add_all([cash, funds])
        s.flush()
        fa = m.Instrument(
            isin="QZ0000000009", name="Qz Alpha Fund", kind="fund", asset_class="equity",
            currency="EUR",
        )  # fmt: skip
        fb = m.Instrument(
            isin="QZ0000000017", name="Qz Beta Fund", kind="fund", asset_class="equity",
            currency="EUR",
        )  # fmt: skip
        s.add_all([fa, fb])
        s.flush()
        return {"cash": cash.id, "funds": funds.id, "fa": fa.id, "fb": fb.id}


@pytest.fixture
def env(tmp_path: Path) -> Iterator[Env]:
    yield from make_env(tmp_path)


def count(env: Env, model: type[Any]) -> int:
    with env.factory() as s:
        return int(s.scalar(select(func.count()).select_from(model)) or 0)
