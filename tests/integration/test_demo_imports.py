"""Phase 3 end to end on the demo (SPEC 13, criteria 1, 3, 7, 12, 13)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import Actor, Role
from app.db import models as m
from app.db.engine import create_db_engine, make_session_factory, upgrade_to_head
from app.imports.profile import ImportProfile
from app.imports.readers.sniff import sniff
from app.imports.sandbox import ReaderSandbox
from app.imports.service import Importer
from app.imports.tmpfiles import TmpFiles
from app.imports.types import (
    ImportError_,
    ImportPreview,
    ImportResult,
    ImportTarget,
    InstrumentKey,
    NewInstrument,
    PreviewDecisions,
)
from tests.imports.service_support import InlineSandbox

REPO = Path(__file__).resolve().parents[2]
ADMIN = Actor(kind="user", id="1", role=Role.ADMIN)
TODAY = date(2026, 12, 20)


# (file, profile, how the target account is given)
FILES: list[tuple[str, str, int | None, bool]] = [
    ("banco_cuenta_corriente.csv", "cuenta_bancaria_csv.yaml", None, True),
    ("banco_cuenta_ahorro.csv", "cuenta_ahorro_csv.yaml", 2, False),
    ("tarjeta_credito_extracto.csv", "tarjeta_credito_csv.yaml", 6, False),
    ("extracto_deposito.xlsx", "extracto_deposito_xlsx.yaml", None, True),
    ("fondos_gestora_operaciones.csv", "fondos_gestora_csv.yaml", 4, False),
    ("operaciones_broker.xls", "operaciones_broker_html.yaml", None, True),
    ("posiciones_2025-12-31.xlsx", "posiciones_xlsx.yaml", None, False),
    ("precios_historicos.xls", "precios_gestora_xls.yaml", None, True),
]
# The only account label that is a contract code, not an account name (broker block capture).
LABELS = {"BR01": "Valores conjunta"}


@dataclass
class World:
    out: Path
    factory: sessionmaker[Session]
    tmp: TmpFiles
    inline: Importer
    real: Importer
    ledger: dict[str, Any]
    profiles: dict[str, int]
    accounts: dict[str, int]
    isins: dict[str, int]


@dataclass
class Imported:
    file: str
    preview: ImportPreview
    result: ImportResult
    leftovers: list[str]


def _structure(factory: sessionmaker[Session], ledger: dict[str, Any]) -> None:
    """Institutions, accounts and instruments of the demo ledger; no movements, no prices."""
    with factory.begin() as s:
        for i in ledger["institutions"]:
            s.add(m.Institution(id=i["id"], name=i["name"], country=i["country"]))
        s.flush()
        for a in ledger["accounts"]:
            s.add(
                m.Account(
                    id=a["id"], institution_id=a["institution_id"], name=a["name"],
                    type=m.AccountType(a["type"]), currency=a["currency"],
                    cash_tracking=a["cash_tracking"], counts_as_liquidity=a["counts_as_liquidity"],
                    track_cashflow=a["track_cashflow"],
                )
            )  # fmt: skip
        for i in ledger["instruments"]:
            s.add(
                m.Instrument(
                    id=i["id"], isin=i["isin"], ticker=i["ticker"], name=i["name"],
                    kind=i["kind"], asset_class=i["asset_class"], currency=i["currency"],
                )
            )  # fmt: skip


def _install_profiles(factory: sessionmaker[Session]) -> dict[str, int]:
    """Install and verify every demo profile (criterion 13: they validate in v1)."""
    ids: dict[str, int] = {}
    with factory.begin() as s:
        for path in sorted((REPO / "demo" / "profiles").glob("*.yaml")):
            profile = ImportProfile.from_yaml(path.read_text("utf-8"))
            row = m.ImportProfile(
                name=profile.name, kind=m.ProfileKind(profile.kind), schema_version=1,
                yaml=profile.to_yaml(), sha256=profile.sha256(),
                status=m.ProfileStatus.VERIFIED,
            )  # fmt: skip
            s.add(row)
            s.flush()
            ids[path.name] = row.id
    return ids


def _make_world(out: Path, root: Path) -> Iterator[World]:
    ledger = json.loads((out / "ledger" / "demo-ledger.json").read_text("utf-8"))
    engine = create_db_engine(root / "caudal.db")
    upgrade_to_head(engine)
    factory = make_session_factory(engine)
    _structure(factory, ledger)
    tmp = TmpFiles.for_data_root(root)
    yield World(
        out=out, factory=factory, tmp=tmp,
        inline=Importer(factory, tmp, InlineSandbox(tmp.tmp_dir), today=lambda: TODAY),
        real=Importer(factory, tmp, ReaderSandbox(tmp.tmp_dir), today=lambda: TODAY),
        ledger=ledger, profiles=_install_profiles(factory),
        accounts={a["name"]: a["id"] for a in ledger["accounts"]},
        isins={i["isin"]: i["id"] for i in ledger["instruments"]},
    )  # fmt: skip
    engine.dispose()


@pytest.fixture(scope="module")
def demo_out(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("demo")
    subprocess.run(  # noqa: S603 - trusted: this interpreter and the repository's own script
        [sys.executable, str(REPO / "demo" / "generate.py"), "--out", str(out), "--seed", "42",
         "--large"],
        check=True, capture_output=True,
    )  # fmt: skip
    return out


@pytest.fixture(scope="module")
def world(demo_out: Path, tmp_path_factory: pytest.TempPathFactory) -> Iterator[World]:
    yield from _make_world(demo_out, tmp_path_factory.mktemp("data"))


def _expected(out: Path, name: str) -> dict[str, Any]:
    data = json.loads((out / "expected" / "imports" / f"{name}.json").read_text("utf-8"))
    assert isinstance(data, dict)
    return data


def _decisions(w: World, pv: ImportPreview) -> PreviewDecisions:
    """The minimum a person does: name the accounts, accept every proposed pair."""
    assert not pv.ambiguous_transfers, "the demo has no ambiguous transfer pairs"
    assert not pv.group_ambiguous, "the demo has no ambiguous securities transfers"
    aliases: dict[str, int] = {}
    for label in pv.unresolved_accounts:
        aliases[label] = w.accounts[LABELS.get(label, label)]
    instruments: dict[InstrumentKey, int | NewInstrument] = {}
    for key in pv.unresolved_instruments:
        assert key.isin in w.isins, "the demo creates no instrument"
        instruments[key] = w.isins[key.isin]
    return PreviewDecisions(
        account_aliases=aliases,
        instrument_aliases=instruments,
        accepted_transfer_pairs=list(pv.transfer_proposals),
        accept_group=[g.key for g in pv.group_proposals],
    )


def run_import(w: World, name: str, profile: str, target: int | None, *, real: bool) -> Imported:
    importer = w.real if real else w.inline
    data = (w.out / name).read_bytes()
    pv = importer.preview(
        data, w.profiles[profile], ImportTarget(account_id=target), ADMIN, file_name=name
    )
    pv = importer.resolve(pv.batch_id, _decisions(w, pv), ADMIN)
    if (pv.transfer_proposals and not pv.accepted_transfer_pairs) or pv.group_proposals:
        pv = importer.resolve(pv.batch_id, _decisions(w, pv), ADMIN)
    assert pv.can_commit, (name, pv.counts, pv.issues[:3])
    result = importer.commit(pv.batch_id, ADMIN, expected_sha256=pv.file_sha256)
    leftovers = sorted(p.name for p in w.tmp.tmp_dir.iterdir())
    return Imported(name, pv, result, leftovers)


@pytest.fixture(scope="module")
def imported(world: World) -> dict[str, Imported]:
    return {
        name: run_import(world, name, profile, target, real=real)
        for name, profile, target, real in FILES
    }


# ---------------------------------------------------------------- database summaries


def _movement_totals(w: World, batch_id: int) -> dict[tuple[str, str], tuple[int, Decimal]]:
    """Per (currency, type): count and exact sum (summed here: SQLite SUM is a float)."""
    out: dict[tuple[str, str], tuple[int, Decimal]] = {}
    with w.factory() as s:
        rows = s.execute(
            select(m.Movement.currency, m.Movement.type, m.Movement.amount).where(
                m.Movement.import_batch_id == batch_id
            )
        ).all()
    for currency, kind, amount in rows:
        n, total = out.get((currency, kind.value), (0, Decimal(0)))
        out[(currency, kind.value)] = (n + 1, total + amount)
    return out


def _movement_units(w: World, batch_id: int) -> dict[str, Decimal]:
    out: dict[str, Decimal] = defaultdict(Decimal)
    with w.factory() as s:
        rows = s.execute(
            select(m.Instrument.isin, m.Movement.type, m.Movement.units)
            .join(m.Instrument, m.Instrument.id == m.Movement.instrument_id)
            .where(m.Movement.import_batch_id == batch_id, m.Movement.units.is_not(None))
        ).all()
    for isin, _kind, units in rows:
        out[isin] += units  # stored with the ledger sign (SPEC 4.3)
    return dict(out)


def _transfer_counts(w: World, batch_id: int) -> tuple[int, int]:
    """(pairs inside the batch, legs paired with another batch)."""
    inside = other = 0
    with w.factory() as s:
        peer = m.Movement.__table__.alias("peer")
        rows = s.execute(
            select(peer.c.import_batch_id)
            .select_from(m.Movement.__table__.join(peer, peer.c.id == m.Movement.transfer_peer_id))
            .where(m.Movement.import_batch_id == batch_id)
        ).all()
    for (peer_batch,) in rows:
        if peer_batch == batch_id:
            inside += 1
        else:
            other += 1
    return inside // 2, other


def _all_batch_movements(w: World) -> int:
    with w.factory() as s:
        return int(s.scalar(select(func.count()).select_from(m.Movement)) or 0)


@pytest.mark.parametrize("name", [f for f, _p, _t, _r in FILES])
def test_first_import_matches_expected(
    world: World, imported: dict[str, Imported], name: str
) -> None:
    exp = _expected(world.out, name)
    got = imported[name]
    counts = dict(got.preview.counts)
    assert counts["error"] == 0 == exp["rows"]["error"]
    if exp["kind"] == "cash":  # the proposed opening balance is one more "ok" row (SPEC 4.3)
        assert exp["opening_balance"] is not None
        counts["ok"] -= 1
    for key in ("ok", "duplicate", "ignored", "skipped"):
        assert counts[key] == exp["rows"][key], (name, key)
    assert got.leftovers == []  # criterion 12
    batch_id = got.result.batch_id

    if exp["kind"] in ("transactions", "cash"):
        totals = _movement_totals(world, batch_id)
        opening = totals.pop(("EUR", "adjustment"), None)
        if exp["opening_balance"] is not None:
            assert opening == (1, Decimal(exp["opening_balance"]["amount"]))
        else:
            assert opening is None
        assert totals == _expected_totals(exp)
        assert got.result.movements == sum(n for n, _ in totals.values()) + (opening is not None)
        if exp["units"] is not None:
            assert _movement_units(world, batch_id) == {
                u["isin"]: Decimal(u["units"]) for u in exp["units"]
            }
        inside, other = _transfer_counts(world, batch_id)
        assert exp["transfers"] == {"paired_in_file": inside, "paired_with_other_files": other}
        if exp["balance_check"] is not None:
            assert exp["balance_check"]["mismatches"] == 0
            assert got.preview.can_commit


def _expected_totals(exp: dict[str, Any]) -> dict[tuple[str, str], tuple[int, Decimal]]:
    """``fee_refund`` is an import alias: it is stored as a ``fee`` with a positive amount
    (SPEC 4.3, IMPORT_PROFILES 12), so the expected rows of both types add up under ``fee``."""
    want: dict[tuple[str, str], tuple[int, Decimal]] = {}
    for t in exp["totals"]:
        kind = {"fee_refund": "fee", "tax_refund": "tax"}.get(t["type"], t["type"])
        n, total = want.get((t["currency"], kind), (0, Decimal(0)))
        want[(t["currency"], kind)] = (n + t["count"], total + Decimal(t["amount"]))
    return want


def test_positions_match_expected(world: World, imported: dict[str, Imported]) -> None:
    name = "posiciones_2025-12-31.xlsx"
    exp = _expected(world.out, name)
    batch_id = imported[name].result.batch_id
    with world.factory() as s:
        rows = s.execute(
            select(m.Account.name, m.Instrument.isin, m.DeclaredPosition.units,
                   m.DeclaredPosition.value, m.PositionSnapshot.as_of)
            .join(m.PositionSnapshot, m.PositionSnapshot.id == m.DeclaredPosition.snapshot_id)
            .join(m.Account, m.Account.id == m.PositionSnapshot.account_id)
            .outerjoin(m.Instrument, m.Instrument.id == m.DeclaredPosition.instrument_id)
            .where(m.PositionSnapshot.import_batch_id == batch_id)
        ).all()  # fmt: skip
    assert {r[4] for r in rows} == {date(2025, 12, 31)}
    held = {(a, i): (u, v) for a, i, u, v, _ in rows if i is not None}
    cash = {a: v for a, i, _u, v, _ in rows if i is None}
    assert held == {
        (p["sheet"], p["isin"]): (Decimal(p["units"]), Decimal(p["value"]))
        for p in exp["positions"]
    }
    assert cash == {c["sheet"]: Decimal(c["value"]) for c in exp["cash"]}


def test_prices_match_expected(world: World, imported: dict[str, Imported]) -> None:
    name = "precios_historicos.xls"
    exp = _expected(world.out, name)
    got = imported[name]
    with world.factory() as s:
        per_isin = dict(
            s.execute(
                select(m.Instrument.isin, func.count())
                .join(m.Price, m.Price.instrument_id == m.Instrument.id)
                .group_by(m.Instrument.isin)
            ).all()
        )
        n_instruments = s.scalar(select(func.count()).select_from(m.Instrument))
        review = s.scalar(select(func.count()).select_from(m.Price).where(m.Price.needs_review))
    # The expected figures are for an empty database. Here the positions file came first and
    # stored one price per instrument on 2025-12-31 (the same value): those are counted "kept".
    assert got.preview.price_counts == {"new": exp["prices"]["count"] - 8, "replaced": 0, "kept": 8}
    assert got.result.prices == exp["prices"]["count"] - 8
    assert per_isin == {b["isin"]: b["ok"] for b in exp["prices"]["by_instrument"]}
    assert sum(per_isin.values()) == exp["prices"]["count"]
    assert got.result.created_instruments == 0
    assert n_instruments == len(world.ledger["instruments"])
    assert got.preview.flagged_prices == 0
    assert review == 0


def test_paired_cash_transfer_across_files_and_fee_refund(
    world: World, imported: dict[str, Imported]
) -> None:
    """Criterion 1: the bank's transfer and the manager's receipt are one pair; the broker's
    refund of a fee is a positive ``fee_refund``."""
    del imported
    with world.factory() as s:
        peer = m.Movement.__table__.alias("peer")
        pairs = s.execute(
            select(m.Movement.account_id, m.Movement.amount, peer.c.account_id, peer.c.amount)
            .select_from(m.Movement.__table__.join(peer, peer.c.id == m.Movement.transfer_peer_id))
            .where(m.Movement.type == "transfer_out", m.Movement.account_id == 1)
        ).all()
        fees = list(s.scalars(select(m.Movement).where(m.Movement.type == "fee")))
    refunds = [f for f in fees if f.amount > 0]
    # 130 transfers to the fund and broker accounts and 59 monthly settlements of the credit card
    assert len(pairs) == 130 + 59
    assert {(a, b) for a, _x, b, _y in pairs} == {(1, 4), (1, 5), (1, 6)}
    assert sum(1 for _a, _x, b, _y in pairs if b == 6) == 59
    assert all(x == -y for _a, x, _b, y in pairs)
    assert len(refunds) == 1  # stored as a positive `fee` (SPEC 4.3)
    assert refunds[0].amount == Decimal("1.5")


def test_reimport_adds_no_movements(world: World, imported: dict[str, Imported]) -> None:
    """Criterion 3."""
    del imported
    before = _all_batch_movements(world)
    for name, profile, target, real in FILES:
        importer = world.real if real else world.inline
        pv = importer.preview(
            (world.out / name).read_bytes(), world.profiles[profile],
            ImportTarget(account_id=target), ADMIN, file_name=name,
        )  # fmt: skip
        exp = _expected(world.out, name)
        if exp["kind"] != "prices":
            assert pv.counts["ok"] == 0, name
            assert pv.counts["duplicate"] + pv.counts["skipped"] > 0
        else:
            assert (pv.price_counts or {}).get("new") == 0
        assert pv.counts["error"] == 0
        importer.discard(pv.batch_id, ADMIN)
        assert sorted(p.name for p in world.tmp.tmp_dir.iterdir()) == []
    assert _all_batch_movements(world) == before


def test_tmp_is_empty_after_a_failed_import(world: World, imported: dict[str, Imported]) -> None:
    """Criterion 12: also with an error."""
    del imported
    with pytest.raises(ImportError_):
        world.inline.preview(
            (world.out / "precios_historicos.xls").read_bytes(),
            world.profiles["fondos_gestora_csv.yaml"], ImportTarget(account_id=4), ADMIN,
        )  # fmt: skip
    assert sorted(p.name for p in world.tmp.tmp_dir.iterdir()) == []


def test_the_real_sandbox_reads_one_file_of_each_type(
    world: World, imported: dict[str, Imported]
) -> None:
    """Criterion 1 with the production reader: CSV, XLS (binary), XLSX and an HTML table.

    The files are detected by content (not by extension), each one is read by the child process
    (`ReaderSandbox`, not the in-process reader) and imports without errors.
    """
    assert isinstance(world.real._sandbox, ReaderSandbox)  # not the inline reader
    detected: set[str] = set()
    for name, profile, _target, real in FILES:
        if not real:
            continue
        file_type = sniff((world.out / name).read_bytes()[:8192]).value
        declared = yaml.safe_load((REPO / "demo" / "profiles" / profile).read_text("utf-8"))
        assert file_type == declared["file"]["type"], name
        detected.add(file_type)
        assert imported[name].preview.counts["error"] == 0
        assert imported[name].preview.counts["ok"] > 0
    assert detected == {"csv", "xls", "xlsx", "html_table"}


@pytest.mark.slow
def test_large_file_imports_in_under_five_seconds(
    demo_out: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    record_property: Callable[[str, object], None],
) -> None:
    """Criterion 7: 10 000 rows, preview and commit, through the real sandbox."""
    gen = _make_world(demo_out, tmp_path)
    w = next(gen)
    try:
        name = "fondos_gestora_operaciones_grande.csv"
        exp = _expected(demo_out, name)
        start = time.perf_counter()
        got = run_import(w, name, "fondos_gestora_csv.yaml", 4, real=True)
        elapsed = time.perf_counter() - start
        record_property("rows_per_import_seconds", round(elapsed, 2))
        with capsys.disabled():
            sys.stdout.write(f"\n[criterion 7] 10000 rows, preview+commit: {elapsed:.2f} s\n")
        assert got.preview.counts["ok"] == exp["rows"]["ok"] == 10_000
        assert got.preview.counts["error"] == 0
        assert got.leftovers == []
        totals = _movement_totals(w, got.result.batch_id)
        assert totals == _expected_totals(exp)
        assert _movement_units(w, got.result.batch_id) == {
            u["isin"]: Decimal(u["units"]) for u in exp["units"]
        }
        # The 5 s budget is for the reference machine (SPEC 13, phase 3 criterion 7). Shared CI
        # runners are slower and noisy, so CI sets CAUDAL_PERF_SLACK to widen it.
        slack = float(os.environ.get("CAUDAL_PERF_SLACK", "1"))
        assert elapsed < 5.0 * slack
    finally:
        gen.close()
