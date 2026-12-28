"""Past prices of one instrument from a file that does not name it (SPEC 16.4.9)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import select

from app.community.catalog import MergedCatalog
from app.db import models as m
from app.imports.types import ImportError_, ImportTarget, Limits, PreviewDecisions, SourceRef
from tests.imports.service_support import ADMIN, Env, add_profile, count, seed
from tests.imports.test_service_kinds import NAV, POSITIONS_PROFILE, PRICES_PROFILE

D = Decimal
CATALOG = Path(__file__).resolve().parents[2] / "profiles" / "community"
ES = CATALOG / "es" / "investing" / "historico-precios-csv"
EN = CATALOG / "us" / "investing" / "historical-prices-csv"
KEEP, REPLACE = m.PriceSourceKind.MANUAL, m.PriceSourceKind.PROVIDER


def _store(env: Env, instrument: int, prices: dict[date, tuple[str, m.PriceSourceKind]]) -> None:
    with env.factory.begin() as s:
        for on, (price, source) in prices.items():
            s.add(
                m.Price(
                    instrument_id=instrument,
                    on_date=on,
                    price=D(price),
                    currency="EUR",
                    source=source,
                    provider="ecb" if source is m.PriceSourceKind.PROVIDER else None,
                )
            )


def _prices(env: Env, instrument: int) -> dict[date, Decimal]:
    with env.factory() as s:
        rows = s.execute(
            select(m.Price.on_date, m.Price.price).where(m.Price.instrument_id == instrument)
        )
        return {on: price for on, price in rows}


def _codes(preview: object) -> set[str]:
    return {i.code for i in preview.issues}  # type: ignore[attr-defined]


def _profile(env: Env, folder: Path) -> int:
    return add_profile(env, (folder / "profile.yaml").read_text())


@pytest.mark.parametrize("folder", [ES, EN], ids=["es", "en"])
def test_fills_only_the_days_without_a_price(env: Env, folder: Path) -> None:
    ids = seed(env)
    _store(
        env,
        ids["fa"],
        {
            date(2026, 3, 13): ("1204.4", REPLACE),
            date(2026, 3, 12): ("1199.4", KEEP),
            date(2026, 3, 6): ("985.3", REPLACE),
        },
    )
    pv = env.importer.preview(
        (folder / "sample.csv").read_bytes(),
        _profile(env, folder),
        ImportTarget(instrument_id=ids["fa"]),
        ADMIN,
    )
    assert pv.can_commit and pv.price_instrument_id == ids["fa"]
    assert pv.price_counts == {"new": 2, "replaced": 0, "kept": 3}
    assert (pv.price_common_days, pv.price_apart_days) == (3, 0)
    assert "W_PRICE_MISMATCH" not in _codes(pv)
    env.importer.commit(pv.batch_id, ADMIN)
    assert _prices(env, ids["fa"]) == {
        date(2026, 3, 13): D("1204.4"),
        date(2026, 3, 12): D("1199.4"),
        date(2026, 3, 11): D("1203.18"),
        date(2026, 3, 8): D("988.12"),  # a Sunday
        date(2026, 3, 6): D("985.3"),
    }
    env.importer.rollback(pv.batch_id, ADMIN)
    assert len(_prices(env, ids["fa"])) == 3


def test_replacing_is_an_option_and_never_touches_the_manual_ones(env: Env) -> None:
    ids = seed(env)
    _store(
        env,
        ids["fa"],
        {date(2026, 3, 13): ("1204.4", REPLACE), date(2026, 3, 12): ("1199.4", KEEP)},
    )
    pv = env.importer.preview(
        (ES / "sample.csv").read_bytes(),
        _profile(env, ES),
        ImportTarget(instrument_id=ids["fa"], replace_prices=True),
        ADMIN,
    )
    assert pv.price_counts == {"new": 3, "replaced": 1, "kept": 1}
    env.importer.commit(pv.batch_id, ADMIN)
    got = _prices(env, ids["fa"])
    assert got[date(2026, 3, 13)] == D("1204.5") and got[date(2026, 3, 12)] == D("1199.4")


def test_warns_when_the_common_days_do_not_look_alike(env: Env) -> None:
    ids = seed(env)
    _store(env, ids["fa"], {date(2026, 3, 13): ("60.1", REPLACE), date(2026, 3, 8): ("988", KEEP)})
    pv = env.importer.preview(
        (ES / "sample.csv").read_bytes(),
        _profile(env, ES),
        ImportTarget(instrument_id=ids["fa"]),
        ADMIN,
    )
    assert "W_PRICE_MISMATCH" in _codes(pv)
    assert (pv.price_common_days, pv.price_apart_days) == (2, 1)
    assert pv.can_commit  # a warning: the person decides


def test_without_an_instrument_only_a_trial_reads_it(env: Env) -> None:
    ids = seed(env)
    pid, data = _profile(env, ES), (ES / "sample.csv").read_bytes()
    with pytest.raises(ImportError_) as refused:
        env.importer.preview(data, pid, ImportTarget(), ADMIN)
    assert refused.value.code == "E_PRICE_INSTRUMENT_REQUIRED"
    pv = env.importer.preview(data, pid, ImportTarget(), ADMIN, trial=True)
    assert pv.counts["ok"] == 5 and pv.counts["error"] == 0
    assert "W_TRIAL_NO_INSTRUMENT" in _codes(pv)
    with pytest.raises(ImportError_) as refused:
        env.importer.commit(pv.batch_id, ADMIN)
    assert refused.value.code == "E_PRICE_INSTRUMENT_REQUIRED"
    assert count(env, m.Price) == 0
    for target, code in (
        (ImportTarget(instrument_id=9999), "E_INSTRUMENT_UNKNOWN"),
        (ImportTarget(instrument_id=ids["fa"]), "E_PRICE_PROFILE_REQUIRED"),
    ):
        used = pid if code == "E_INSTRUMENT_UNKNOWN" else add_profile(env, POSITIONS_PROFILE)
        with pytest.raises(ImportError_) as refused:
            env.importer.preview(data, used, target, ADMIN)
        assert refused.value.code == code


def test_a_file_that_names_instruments_only_gives_those_of_the_screen(env: Env) -> None:
    ids = seed(env)
    pid = add_profile(env, PRICES_PROFILE)
    other = NAV.replace(b"2024-01-04;QZ0000000025;3.00;EUR\n", b"")
    pv = env.importer.preview(other, pid, ImportTarget(instrument_id=ids["fb"]), ADMIN)
    assert pv.counts["skipped"] == 3 and pv.counts["ok"] == 0 and not pv.can_commit
    pv = env.importer.preview(other, pid, ImportTarget(instrument_id=ids["fa"]), ADMIN)
    assert pv.price_counts == {"new": 3, "replaced": 0, "kept": 0}


def test_an_instrument_is_never_chosen_by_an_empty_key(env: Env) -> None:
    seed(env)
    pid, data = _profile(env, ES), (ES / "sample.csv").read_bytes()
    pv = env.importer.preview(data, pid, ImportTarget(), ADMIN, trial=True)
    pv = env.importer.resolve(pv.batch_id, PreviewDecisions(), ADMIN)
    assert not pv.unresolved_instruments


def test_the_header_is_recognized_and_nothing_else(env: Env, tmp_path: Path) -> None:
    seed(env)
    catalog = MergedCatalog(tmp_path, CATALOG)
    es, en = (ES / "sample.csv").read_bytes(), (EN / "sample.csv").read_bytes()
    found = env.importer.propose_price_profiles(es, catalog, ADMIN)
    assert [o.ref for o in found.offered] == ["es/investing/historico-precios-csv"]
    assert not found.verified and not found.unverified
    found = env.importer.propose_price_profiles(en, catalog, ADMIN)
    assert [o.ref for o in found.offered] == ["us/investing/historical-prices-csv"]
    pid = _profile(env, EN)
    found = env.importer.propose_price_profiles(en, catalog, ADMIN)
    assert [p.profile_id for p in found.verified] == [pid] and not found.offered
    with env.factory.begin() as s:
        row = s.get(m.ImportProfile, pid)
        assert row is not None
        row.status = m.ProfileStatus.UNVERIFIED
    found = env.importer.propose_price_profiles(en, catalog, ADMIN)
    assert [p.profile_id for p in found.unverified] == [pid] and not found.verified
    unknown = es.replace("Último".encode(), b"Cierre")
    assert env.importer.propose_price_profiles(unknown, catalog, ADMIN) == type(found)([], [], [])


def test_a_file_with_too_many_rows_is_told_apart_from_an_unknown_one(
    env: Env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(env.importer, "_limits", Limits(max_rows=3))
    with pytest.raises(ImportError_) as caught:
        env.importer.propose_price_profiles(
            (ES / "sample.csv").read_bytes(), MergedCatalog(tmp_path, CATALOG), ADMIN
        )
    assert caught.value.code == "E_FILE_LIMIT"


def test_the_same_number_is_read_by_the_language_of_the_file(env: Env) -> None:
    """«45,120» is 45.12 in Spanish and 45,120 in English."""
    ids = seed(env)
    es = '"Fecha","Último","Apertura","Máximo","Mínimo","% var."\n"02.03.2026","45,120","","","",""\n'
    en = '"Date","Price","Open","High","Low","Change %"\n"Mar 02, 2026","45,120","","","",""\n'
    for text, folder, want in ((es, ES, "45.12"), (en, EN, "45120")):
        pv = env.importer.preview(
            text.encode(),
            _profile(env, folder),
            ImportTarget(instrument_id=ids["fa"], replace_prices=True),
            ADMIN,
        )
        env.importer.commit(pv.batch_id, ADMIN)
        assert _prices(env, ids["fa"])[date(2026, 3, 2)] == D(want)


@pytest.mark.parametrize("cell", ["12.34,5", "1,2,3", "45,120.5", "-3,1", "0", "=1+1", "12 345,1"])
def test_a_doubtful_price_is_an_error(env: Env, cell: str) -> None:
    ids = seed(env)
    text = f'"Fecha","Último","Apertura","Máximo","Mínimo","% var."\n"02.03.2026","{cell}","","","",""\n'
    pv = env.importer.preview(
        text.encode(), _profile(env, ES), ImportTarget(instrument_id=ids["fa"]), ADMIN
    )
    assert pv.counts["error"] == 1 and not pv.can_commit
    assert pv.issues[0].ref == SourceRef(1, 2, None) or pv.issues[0].ref.row == 2


@settings(
    max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(tail=st.text(max_size=120))
def test_any_text_gives_a_preview_or_a_known_error(env: Env, tail: str) -> None:
    with env.factory() as s:
        found = s.scalar(select(m.Instrument.id).order_by(m.Instrument.id).limit(1))
        pid = s.scalar(select(m.ImportProfile.id).limit(1))
    iid = found if found is not None else seed(env)["fa"]
    pid = pid if pid is not None else _profile(env, ES)
    data = (ES / "sample.csv").read_bytes() + tail.encode("utf-8", "surrogatepass")
    try:
        pv = env.importer.preview(data, pid, ImportTarget(instrument_id=iid), ADMIN)
    except ImportError_:
        return
    assert sum(pv.counts.values()) >= 1
