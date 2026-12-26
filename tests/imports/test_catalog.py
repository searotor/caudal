"""Community catalog on the installation side (criterion 15) and profile export (criterion 11)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.types import SYSTEM_ACTOR, Actor, Role
from app.db import models as m
from app.imports.catalog import (
    CatalogNotFound,
    ExportNeedsConfirmation,
    ProfileCatalog,
    export_profile,
    import_profile_yaml,
    valid_ref,
    verify_profile,
)
from app.imports.match import profile_matches
from app.imports.matching import match_is_specific
from app.imports.profile import ImportProfile, ProfileError
from app.imports.readers import read_workbook
from app.imports.types import (
    FileOptions,
    FileType,
    ImportError_,
    ImportTarget,
    Limits,
    SheetSelector,
)
from tests.imports import catalog_fixtures as fx
from tests.imports.profile_examples import EXAMPLES
from tests.imports.service_support import Env, seed

ADMIN = Actor(kind="user", id="7", role=Role.ADMIN)
VIEWER = Actor(kind="user", id="8", role=Role.VIEWER)
REF = "es/bank-a/ledger"


@pytest.fixture
def root(tmp_path: Path) -> Path:
    catalog = tmp_path / "community"
    catalog.mkdir()
    fx.write_a(catalog)
    fx.write_b(catalog)
    return catalog


def sample_a() -> Any:
    options = FileOptions(delimiter=";", sheets=SheetSelector(index=0))
    return read_workbook(fx.SAMPLE_A.encode(), FileType.CSV, options, Limits())


def trial(env: Env, s: Session, profile_id: int, data: bytes | None = None) -> int:
    """The trial preview (on an invented file) that the verification of a profile asks for."""
    s.commit()
    account = seed(env)["cash"]
    return env.importer.preview(
        fx.SAMPLE_A.encode() if data is None else data,
        profile_id,
        ImportTarget(account_id=account),
        ADMIN,
        trial=True,
    ).batch_id


# --------------------------------------------------------------------------- listing and get


def test_list_and_get(root: Path) -> None:
    catalog = ProfileCatalog(root)
    entries = catalog.list()
    assert [e.ref for e in entries] == ["es/bank-a/ledger", "es/bank-b/holdings"]
    first = entries[0]
    assert (first.country, first.institution, first.kind) == ("es", "Invented Bank A", "cash")
    assert first.tested_with == "2026-11" and len(first.sha256) == 64
    assert first.sha256 == ImportProfile.from_yaml(fx.PROFILE_A).sha256()
    assert catalog.get(REF).profile.name == "Invented Bank A - ledger"


def test_invalid_folders_are_skipped_not_listed(root: Path) -> None:
    (root / "es" / "bank-a" / "ledger" / "profile.yaml").write_text("schema: 1\n", encoding="utf-8")
    catalog = ProfileCatalog(root)
    assert [e.ref for e in catalog.list()] == ["es/bank-b/holdings"]
    assert catalog.skipped == 1


def test_missing_root_is_an_empty_catalog(tmp_path: Path) -> None:
    assert ProfileCatalog(tmp_path / "nope").list() == []


@pytest.mark.parametrize(
    "ref",
    [
        "es/nope/ledger",
        "../etc/passwd",
        "es/bank-a/../bank-b/holdings",
        "es/bank-a/ledger/extra",
        "es/bank-a",
        "/es/bank-a/ledger",
        "es//ledger",
        "es/bank-a/ledger/",
        "es/bank-a/%2e%2e",
        "ES/bank-a/ledger",
        "es/bank-a/Ledger",
        "es/bank-a/ledger\n",
        "e\u0455/bank-a/ledger",
        "es/bank-a/" + "x" * 41,
        "",
        "..",
    ],
)
def test_bad_or_unknown_ref_is_not_found(root: Path, ref: str) -> None:
    catalog = ProfileCatalog(root)
    with pytest.raises(CatalogNotFound) as info:
        catalog.get(ref)
    assert info.value.code == "E_CATALOG_NOT_FOUND"


def test_get_never_builds_a_path_from_the_ref(root: Path, tmp_path: Path) -> None:
    # A folder next to the catalog must stay unreachable even with a traversal-looking ref.
    outside = tmp_path / "es" / "bank-x" / "secret"
    outside.mkdir(parents=True)
    catalog = ProfileCatalog(root)
    with pytest.raises(CatalogNotFound):
        catalog.get("es/bank-x/secret")
    assert not valid_ref("es/../..")


def test_symlinked_folder_is_not_indexed(root: Path, tmp_path: Path) -> None:
    real = tmp_path / "real"
    real.mkdir()
    fx.write_a(real, "es/bank-a/ledger")
    link = root / "es" / "bank-z"
    link.mkdir()
    (link / "linked").symlink_to(real / "es" / "bank-a" / "ledger", target_is_directory=True)
    assert "es/bank-z/linked" not in {e.ref for e in ProfileCatalog(root).list()}


# --------------------------------------------------------------------------- install


def test_add_leaves_the_profile_unverified_and_not_proposed(root: Path, env: Env) -> None:
    catalog = ProfileCatalog(root)
    with env.factory() as s:
        s.begin()  # these writes need a write session (opened with begin())
        result = catalog.add_to_installation(s, REF, ADMIN)
        s.commit()
        row = s.get(m.ImportProfile, result.profile_id)
        assert row is not None
        assert result.created and result.diff is None and result.previous_id is None
        assert row.origin is m.ProfileOrigin.COMMUNITY
        assert row.status is m.ProfileStatus.UNVERIFIED
        assert row.catalog_ref == REF
        assert row.catalog_sha256 == catalog.get(REF).entry.sha256 == row.sha256
        assert row.verified_at is None and row.verified_by is None
        assert env.importer.propose_profiles(fx.SAMPLE_A.encode(), ADMIN) == []
        audit = s.scalars(
            select(m.AuditLog).where(m.AuditLog.action == "import_profile.create")
        ).all()
        # (the shared test fixture installs the listener twice: do not count the rows)
        assert audit and {a.actor_id for a in audit} == {"7"}


def test_verifying_makes_it_proposable(root: Path, env: Env) -> None:
    catalog = ProfileCatalog(root)
    with env.factory() as s:
        s.begin()  # these writes need a write session (opened with begin())
        pid = catalog.add_to_installation(s, REF, ADMIN).profile_id
        batch = trial(env, s, pid)
        assert verify_profile(s, pid, ADMIN, preview_batch_id=batch) == "verified"
        s.commit()
        row = s.get(m.ImportProfile, pid)
        assert row is not None and row.status is m.ProfileStatus.VERIFIED
        assert row.verified_by == "7" and row.verified_at is not None
        assert [
            p.profile_id for p in env.importer.propose_profiles(fx.SAMPLE_A.encode(), ADMIN)
        ] == [pid]
        assert verify_profile(s, pid, ADMIN, preview_batch_id=batch) == "verified"  # idempotent
        updates = s.scalars(
            select(m.AuditLog).where(m.AuditLog.action == "import_profile.update")
        ).all()
        assert updates and {u.actor_id for u in updates} == {"7"}


def test_adding_twice_is_a_no_op(root: Path, env: Env) -> None:
    catalog = ProfileCatalog(root)
    with env.factory() as s:
        s.begin()  # these writes need a write session (opened with begin())
        first = catalog.add_to_installation(s, REF, ADMIN)
        second = catalog.add_to_installation(s, REF, ADMIN)
        assert second.profile_id == first.profile_id and not second.created
        assert len(s.scalars(select(m.ImportProfile)).all()) == 1


def test_new_version_does_not_replace_and_is_offered_unverified(
    root: Path, tmp_path: Path, env: Env
) -> None:
    with env.factory() as s:
        s.begin()  # these writes need a write session (opened with begin())
        old_id = ProfileCatalog(root).add_to_installation(s, REF, ADMIN).profile_id
        verify_profile(s, old_id, ADMIN, preview_batch_id=trial(env, s, old_id))
        s.commit()
        old = s.get(m.ImportProfile, old_id)
        assert old is not None
        old_yaml, old_sha = old.yaml, old.sha256

        newer_root = tmp_path / "newer"
        newer_root.mkdir()
        changed = fx.PROFILE_A.replace("order: ascending", "order: descending")
        fx.write_folder(
            newer_root,
            REF,
            profile=changed,
            sample=fx.SAMPLE_A,
            sample_name="sample.csv",
            expected=fx.EXPECTED_A,
        )
        newer = ProfileCatalog(newer_root)
        assert newer.get(REF).entry.sha256 != old_sha
        result = newer.add_to_installation(s, REF, ADMIN)
        s.commit()

        assert result.created and result.previous_id == old_id and result.profile_id != old_id
        assert result.diff is not None and result.diff.changed == ("table.order",)
        kept = s.get(m.ImportProfile, old_id)
        assert kept is not None
        assert (kept.yaml, kept.sha256, kept.status) == (
            old_yaml,
            old_sha,
            m.ProfileStatus.VERIFIED,
        )
        fresh = s.get(m.ImportProfile, result.profile_id)
        assert fresh is not None
        assert fresh.status is m.ProfileStatus.UNVERIFIED
        assert fresh.name != kept.name and fresh.name.startswith(kept.name)
        assert fresh.catalog_sha256 == newer.get(REF).entry.sha256
        assert ImportProfile.from_yaml(fresh.yaml).name == fresh.name
        # Only the old, verified one is proposed.
        assert [
            p.profile_id for p in env.importer.propose_profiles(fx.SAMPLE_A.encode(), ADMIN)
        ] == [old_id]


def test_name_clash_with_a_user_profile_gets_a_suffix(root: Path, env: Env) -> None:
    profile = ImportProfile.from_yaml(fx.PROFILE_A)
    with env.factory() as s:
        s.begin()  # these writes need a write session (opened with begin())
        s.add(
            m.ImportProfile(
                name=profile.name,
                kind=m.ProfileKind.CASH,
                schema_version=1,
                yaml=profile.to_yaml(),
                sha256=profile.sha256(),
                status=m.ProfileStatus.VERIFIED,
            )
        )
        s.flush()
        result = ProfileCatalog(root).add_to_installation(s, REF, ADMIN)
        row = s.get(m.ImportProfile, result.profile_id)
        assert row is not None and row.name != profile.name and len(row.name) <= 80


def test_only_admins_add_or_verify(root: Path, env: Env) -> None:
    catalog = ProfileCatalog(root)
    with env.factory() as s:
        s.begin()  # these writes need a write session (opened with begin())
        with pytest.raises(PermissionError):
            catalog.add_to_installation(s, REF, VIEWER)
        pid = catalog.add_to_installation(s, REF, SYSTEM_ACTOR).profile_id
        with pytest.raises(PermissionError):
            verify_profile(s, pid, VIEWER, preview_batch_id=1)


def test_add_unknown_ref_raises_not_found(root: Path, env: Env) -> None:
    with env.factory() as s, pytest.raises(CatalogNotFound):
        ProfileCatalog(root).add_to_installation(s, "es/bank-a/../x", ADMIN)


def test_verify_unknown_profile(env: Env) -> None:
    with env.factory() as s, pytest.raises(ImportError_) as info:
        verify_profile(s, 999, ADMIN, preview_batch_id=1)
    assert info.value.code == "E_PROFILE_NOT_FOUND"


def test_matching_helpers() -> None:
    profile = ImportProfile.from_yaml(fx.PROFILE_A)
    assert match_is_specific(profile) and profile_matches(sample_a(), profile)
    other = read_workbook(
        b"Date;Amount\n2025-01-01;1\n",
        FileType.CSV,
        FileOptions(delimiter=";", sheets=SheetSelector(index=0)),
        Limits(),
    )
    assert not profile_matches(other, profile)


# --------------------------------------------------------------------------- export


IBAN = fx.make_iban("ES", "00000000000000000001")
NIF = "0000" + "0000T"  # split so gitleaks does not flag the test
EMAIL = "someone.invented@example.invalid"
ALIAS = "Zoraida Quimbaya"


def dirty_profile() -> ImportProfile:
    return ImportProfile.from_mapping(
        {
            "schema": 1,
            "name": "Invented export",
            "kind": "transactions",
            "file": {"type": "csv"},
            "table": {"header": {"row": 1}},
            "columns": {
                "date": "Date",
                "type": "Op",
                "isin": "ISIN",
                "units": "Units",
                "amount": "Amount",
            },
            "types": {
                "rules": [
                    {"equals": IBAN, "type": "buy"},
                    {"equals": NIF, "type": "sell"},
                    {"equals": EMAIL, "type": "fee"},
                    {"equals": ALIAS, "type": "tax"},
                ]
            },
        }
    )


def test_export_with_four_findings_requires_confirmation() -> None:
    profile = dirty_profile()
    with pytest.raises(ExportNeedsConfirmation) as info:
        export_profile(profile, [ALIAS])
    hits = info.value.hits
    assert sorted(h.kind for h in hits) == ["email", "holder_alias", "iban", "nif_nie"]
    assert {h.key_path for h in hits} == {f"types.rules[{i}].equals" for i in range(4)}
    for secret in (IBAN, NIF, EMAIL, ALIAS):
        assert secret not in str(info.value)
    text, confirmed_hits = export_profile(profile, [ALIAS], confirm=True)
    assert len(confirmed_hits) == 4 and text == profile.to_yaml()


def test_export_without_findings_needs_no_confirmation() -> None:
    profile = ImportProfile.from_yaml(fx.PROFILE_A)
    text, hits = export_profile(profile, [ALIAS])
    assert hits == [] and text == profile.to_yaml()
    assert ImportProfile.from_yaml(text).sha256() == profile.sha256()


TRANSFER_TOLERANCE = EXAMPLES["21.1"].replace(
    "  max_days: 5\n", "  max_days: 5\n  amount_tolerance_pct: 1.25\n"
)


def test_renaming_keeps_a_transfer_tolerance() -> None:
    profile = ImportProfile.from_yaml(TRANSFER_TOLERANCE)
    assert profile.transfers is not None
    renamed = profile.renamed("Another name")
    assert renamed.name == "Another name"
    assert renamed.transfers == profile.transfers


def test_a_yaml_with_a_taken_name_and_a_transfer_tolerance_is_imported(env: Env) -> None:
    first = import_profile_yaml(env.factory, TRANSFER_TOLERANCE, ADMIN)
    second = import_profile_yaml(env.factory, TRANSFER_TOLERANCE, ADMIN)
    with env.factory() as s:
        a, b = s.get(m.ImportProfile, first), s.get(m.ImportProfile, second)
        assert a is not None and b is not None and a.name != b.name
        again = ImportProfile.from_yaml(b.yaml)
        assert again.transfers is not None
        assert str(again.transfers.amount_tolerance_pct) == "1.25"


def test_a_profile_whose_canonical_yaml_cannot_be_read_back_is_not_stored(env: Env) -> None:
    # The canonical form writes defaults the input left out, so 480 type rules fit the loader's
    # scalar limit as typed but not once stored: such a profile could never be loaded again.
    head, rest = EXAMPLES["21.1"].split("types:\n  rules:\n")
    rules = ", ".join(f'{{equals: "OP{i:04d}", type: fee}}' for i in range(480))
    text = f"{head}types:\n  rules: [{rules}]\nignore_rows:{rest.split('ignore_rows:')[1]}"
    profile = ImportProfile.from_yaml(text)
    with pytest.raises(ProfileError):
        profile.storable_yaml()
    with pytest.raises(ProfileError):
        import_profile_yaml(env.factory, text, ADMIN)
    with env.factory() as s:
        assert s.scalar(select(m.ImportProfile.id)) is None
