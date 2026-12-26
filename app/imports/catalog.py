"""Community profile catalog (SPEC 6.5, THREAT_MODEL 4.12) and profile export (PER-I1).

The catalog is a read-only directory tree ``<country>/<institution>/<profile>/`` shipped inside the
image (D-17). It is scanned once when :class:`ProfileCatalog` is created and the result is an
index ``ref -> content``: a ``ref`` coming from a request is validated and only looked up in that
index, it is **never** used to build a path (COM-T3). Profiles are data, not code, and always
enter an installation as ``unverified`` (IMPORT_PROFILES 17 bis); a newer version with another
SHA-256 never replaces the installed one (COM-T2).

Nothing here logs or raises with profile or file contents: only codes, refs, key paths and counts.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.types import Actor, Role
from app.db import models as m
from app.db.audit import acting_as
from app.db.types import utc_now_text
from app.imports.personal import scan_personal_data
from app.imports.profile import ImportProfile, load_profile_yaml
from app.imports.types import CatalogEntry, ImportError_, PersonalDataHit, ProfileError
from app.logging import log_event

log = logging.getLogger(__name__)

MAX_PROFILE_BYTES: Final = 64 * 1024
MAX_META_BYTES: Final = 4 * 1024
MAX_EXPECTED_BYTES: Final = 16 * 1024
MAX_DIFF_PATHS: Final = 200

COUNTRY_RE: Final = re.compile(r"[a-z]{2}")
SLUG_RE: Final = re.compile(r"[a-z0-9_-]{1,40}")
REF_RE: Final = re.compile(r"[a-z]{2}/[a-z0-9_-]{1,40}/[a-z0-9_-]{1,40}")
_MONTH_RE: Final = re.compile(r"[0-9]{4}-(?:0[1-9]|1[0-2])")
_DATE_RE: Final = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_BAD_CHARS: Final = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})


# Where the image puts the catalog (docker/Dockerfile): the application is installed into the
# virtual environment, so it is not next to the ``app`` package there.
IMAGE_CATALOG_ROOT: Final = Path("/opt/caudal/profiles/community")


def default_catalog_root() -> Path:
    """The image's ``profiles/community``, or in a checkout the one next to ``app``."""
    if IMAGE_CATALOG_ROOT.is_dir():
        return IMAGE_CATALOG_ROOT
    return Path(__file__).resolve().parents[2] / "profiles" / "community"


# --------------------------------------------------------------------------- errors


class CatalogNotFound(ImportError_):
    """The ``ref`` is malformed or not in the catalog. The API maps this to 404."""

    def __init__(self) -> None:
        super().__init__("E_CATALOG_NOT_FOUND")


class ExportNeedsConfirmation(ImportError_):
    """The profile has personal-data findings and the download was not confirmed (PER-I1)."""

    def __init__(self, hits: Sequence[PersonalDataHit]) -> None:
        super().__init__("E_EXPORT_NEEDS_CONFIRMATION", f"{len(hits)} findings")
        self.hits = tuple(hits)


# --------------------------------------------------------------------------- meta.yaml


def _text(value: str) -> str:
    import unicodedata

    if any(unicodedata.category(ch) in _BAD_CHARS for ch in value):
        raise ValueError("control characters")
    return value


class CatalogMeta(BaseModel):
    """``meta.yaml`` of a catalog folder (SPEC 6.5). Strict: unknown keys are rejected."""

    model_config = ConfigDict(
        extra="forbid",
        frozen=True,
        strict=True,
        hide_input_in_errors=True,
        str_strip_whitespace=True,
    )

    institution: str = Field(min_length=1, max_length=80)
    country: str = Field(pattern=r"^[A-Za-z]{2}$")
    document: str = Field(min_length=1, max_length=200)
    contributed: str  # ISO date, quoted in the YAML
    tested_with: str  # "YYYY-MM", quoted in the YAML

    @field_validator("institution", "document")
    @classmethod
    def _no_controls(cls, value: str) -> str:
        return _text(value)

    @field_validator("contributed")
    @classmethod
    def _date(cls, value: str) -> str:
        if not _DATE_RE.fullmatch(value):
            raise ValueError("date")
        date.fromisoformat(value)
        return value

    @field_validator("tested_with")
    @classmethod
    def _month(cls, value: str) -> str:
        if not _MONTH_RE.fullmatch(value):
            raise ValueError("month")
        return value


def parse_meta(text: str | bytes) -> CatalogMeta:
    """Parse ``meta.yaml`` with the profile loader (safe, no anchors or duplicate keys).

    ``contributed`` and ``tested_with`` must be quoted strings (``"2026-12-20"``, ``"2026-11"``):
    the loader rejects YAML timestamps. Raises :class:`ProfileError` (no values).
    """
    if len(text) > MAX_META_BYTES:
        raise ProfileError("E_PROFILE_TOO_LARGE")
    data = load_profile_yaml(text)
    try:
        return CatalogMeta.model_validate(data)
    except ValidationError as exc:
        loc = exc.errors(include_url=False, include_input=False)[0]["loc"]
        raise ProfileError("E_PROFILE_VALUE", ".".join(str(p) for p in loc) or None) from None


# --------------------------------------------------------------------------- catalog items


@dataclass(frozen=True, slots=True)
class CatalogItem:
    entry: CatalogEntry
    profile: ImportProfile
    meta: CatalogMeta


@dataclass(frozen=True, slots=True)
class ProfileDiff:
    """Key paths (never values) that differ between two versions of a profile."""

    added: tuple[str, ...]
    removed: tuple[str, ...]
    changed: tuple[str, ...]

    @property
    def empty(self) -> bool:
        return not (self.added or self.removed or self.changed)


@dataclass(frozen=True, slots=True)
class AddResult:
    profile_id: int
    created: bool  # False: this exact version (same catalog SHA-256) was already installed
    diff: ProfileDiff | None  # against the previously installed version of the same ref
    previous_id: int | None  # the installed version that was NOT replaced


def valid_ref(ref: object) -> bool:
    """``<country>/<institution>/<profile>`` with ``[a-z]{2}`` and ``[a-z0-9_-]{1,40}``."""
    return isinstance(ref, str) and REF_RE.fullmatch(ref) is not None


def _read_limited(path: Path, limit: int) -> bytes:
    with path.open("rb") as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise ProfileError("E_PROFILE_TOO_LARGE")
    return data


def _flatten(value: Any, path: str, out: dict[str, Any]) -> None:
    if isinstance(value, Mapping):
        for key, child in value.items():
            _flatten(child, f"{path}.{key}" if path else str(key), out)
    elif isinstance(value, list | tuple):
        for i, child in enumerate(value):
            _flatten(child, f"{path}[{i}]", out)
    else:
        out[path] = value


def diff_profiles(old: ImportProfile, new: ImportProfile) -> ProfileDiff:
    """Key-path diff of the canonical forms of two profiles."""
    a: dict[str, Any] = {}
    b: dict[str, Any] = {}
    _flatten(old.to_canonical_data(), "", a)
    _flatten(new.to_canonical_data(), "", b)
    added = sorted(set(b) - set(a))[:MAX_DIFF_PATHS]
    removed = sorted(set(a) - set(b))[:MAX_DIFF_PATHS]
    changed = sorted(k for k in set(a) & set(b) if a[k] != b[k])[:MAX_DIFF_PATHS]
    return ProfileDiff(tuple(added), tuple(removed), tuple(changed))


# --------------------------------------------------------------------------- the catalog


class ProfileCatalog:
    """Read-only view of ``profiles/community`` (SPEC 6.5)."""

    def __init__(self, root: Path | None = None) -> None:
        self._root = (root if root is not None else default_catalog_root()).resolve()
        self._index: dict[str, CatalogItem] = {}
        self._skipped = 0
        self._scan()

    @property
    def skipped(self) -> int:
        """Folders of the tree that were ignored because they do not validate."""
        return self._skipped

    # ------------------------------------------------------------------ scanning

    def _dirs(self, parent: Path, pattern: re.Pattern[str]) -> Sequence[Path]:
        try:
            children = sorted(parent.iterdir(), key=lambda p: p.name)
        except OSError:
            return []
        return [
            p for p in children if pattern.fullmatch(p.name) and p.is_dir() and not p.is_symlink()
        ]

    def _scan(self) -> None:
        if not self._root.is_dir():
            return
        for country in self._dirs(self._root, COUNTRY_RE):
            for entity in self._dirs(country, SLUG_RE):
                for leaf in self._dirs(entity, SLUG_RE):
                    ref = f"{country.name}/{entity.name}/{leaf.name}"
                    try:
                        self._index[ref] = self._load(ref, leaf)
                    except (ImportError_, OSError, ValueError) as exc:
                        self._skipped += 1
                        log_event(
                            log,
                            logging.WARNING,
                            "CATALOG_ENTRY_INVALID",
                            reason=getattr(exc, "code", "E_CATALOG_IO"),
                        )

    def _load(self, ref: str, folder: Path) -> CatalogItem:
        resolved = folder.resolve()
        if not resolved.is_relative_to(self._root):
            raise ProfileError("E_PROFILE_VALUE")
        files = {}
        for name in ("profile.yaml", "meta.yaml"):
            path = folder / name
            if path.is_symlink() or not path.is_file():
                raise ProfileError("E_PROFILE_VALUE")
            files[name] = _read_limited(path, MAX_PROFILE_BYTES)
        profile = ImportProfile.from_yaml(files["profile.yaml"])
        meta = parse_meta(files["meta.yaml"])
        if meta.country.lower() != ref.split("/", 1)[0]:
            raise ProfileError("E_PROFILE_VALUE", "country")
        entry = CatalogEntry(
            ref=ref,
            country=ref.split("/", 1)[0],
            institution=meta.institution,
            document=meta.document,
            kind=profile.kind,
            sha256=profile.sha256(),
            tested_with=meta.tested_with,
        )
        return CatalogItem(entry, profile, meta)

    # ------------------------------------------------------------------ public API

    def list(self) -> Sequence[CatalogEntry]:
        """Every valid entry, sorted by ``ref``."""
        return [self._index[ref].entry for ref in sorted(self._index)]

    def get(self, ref: str) -> CatalogItem:
        """The entry for ``ref``; :class:`CatalogNotFound` if malformed (also ``..``, extra ``/``,
        absolute paths, Unicode look-alikes) or not in the catalog."""
        if not valid_ref(ref):
            raise CatalogNotFound
        item = self._index.get(ref)
        if item is None:
            raise CatalogNotFound
        return item

    def add_to_installation(self, session: Session, ref: str, actor: Actor) -> AddResult:
        """Copy a catalog profile into ``import_profile`` as ``community`` / ``unverified``.

        If an installed copy of the same ref has another SHA-256 it is left untouched: the new
        version is inserted as another ``unverified`` profile (different name) and the key diff
        against the installed one is returned (COM-T2). The same version twice is a no-op.
        The caller commits.
        """
        _require_admin(actor)
        item = self.get(ref)
        sha = item.entry.sha256
        installed = list(
            session.scalars(
                select(m.ImportProfile)
                .where(m.ImportProfile.catalog_ref == ref, m.ImportProfile.archived_at.is_(None))
                .order_by(m.ImportProfile.id)
            )
        )
        same = next((p for p in installed if p.catalog_sha256 == sha), None)
        if same is not None:
            return AddResult(same.id, created=False, diff=None, previous_id=None)
        previous = installed[-1] if installed else None
        profile = item.profile
        name = _unique_name(session, profile.name, sha)
        if name != profile.name:
            profile = profile.renamed(name)
        row = m.ImportProfile(
            name=name,
            kind=m.ProfileKind(profile.kind),
            schema_version=profile.schema_version,
            origin=m.ProfileOrigin.COMMUNITY,
            catalog_ref=ref,
            catalog_sha256=sha,
            revision=1,
            yaml=profile.storable_yaml(),
            sha256=profile.sha256(),
            status=m.ProfileStatus.UNVERIFIED,
        )
        with acting_as(actor):
            session.add(row)
            session.flush()
        diff: ProfileDiff | None = None
        if previous is not None:
            try:
                diff = diff_profiles(ImportProfile.from_yaml(previous.yaml), item.profile)
            except ProfileError:
                diff = None
        return AddResult(
            row.id, created=True, diff=diff, previous_id=previous.id if previous else None
        )


def _require_admin(actor: Actor) -> None:
    if actor.role is not Role.ADMIN:
        raise PermissionError("admin role required")


def _unique_name(session: Session, base: str, sha: str) -> str:
    """``base`` if free, else ``base [<sha8>]`` (and a counter if even that is taken)."""
    taken = set(session.scalars(select(m.ImportProfile.name)))
    if base in taken:
        suffix = f" [{sha[:8]}]"
        candidate = base[: 80 - len(suffix)] + suffix
        counter = 2
        while candidate in taken:
            suffix = f" [{sha[:8]}-{counter}]"
            candidate = base[: 80 - len(suffix)] + suffix
            counter += 1
        return candidate
    return base


def import_profile_yaml(target: Session | sessionmaker[Session], text: str, actor: Actor) -> int:
    """Install a profile that comes as YAML (an import or a hand edit): ``user`` / ``unverified``.

    The text is validated with ``ImportProfile.from_yaml`` (``yaml.safe_load`` and a strict
    schema; ``ProfileError`` if it does not pass). Whatever the YAML says, the row is always
    ``origin='user'`` and ``status='unverified'``: it is not proposed and cannot be used until
    ``verify_profile`` (IMPORT_PROFILES 17 bis). A taken name gets a ``[<sha8>]`` suffix. With a
    ``sessionmaker`` the function runs its own transaction; with a ``Session`` the caller commits
    (like ``add_to_installation``). Admin only.
    """
    _require_admin(actor)
    if isinstance(target, sessionmaker):
        with target.begin() as session:
            return _insert_yaml(session, text, actor)
    return _insert_yaml(target, text, actor)


def _insert_yaml(session: Session, text: str, actor: Actor) -> int:
    profile = ImportProfile.from_yaml(text)
    sha = profile.sha256()
    name = _unique_name(session, profile.name, sha)
    if name != profile.name:
        profile = profile.renamed(name)
    row = m.ImportProfile(
        name=name,
        kind=m.ProfileKind(profile.kind),
        schema_version=profile.schema_version,
        origin=m.ProfileOrigin.USER,
        revision=1,
        yaml=profile.storable_yaml(),
        sha256=profile.sha256(),
        status=m.ProfileStatus.UNVERIFIED,
    )
    with acting_as(actor):
        session.add(row)
        session.flush()
    return row.id


def verify_profile(
    session: Session, profile_id: int, actor: Actor, *, preview_batch_id: int
) -> Literal["verified"]:
    """Mark an installed profile as verified (IMPORT_PROFILES 17 bis). Admin only.

    Verification needs the trial: ``preview_batch_id`` is the preview of this very profile
    (``Importer.preview(..., trial=True)``) over a file of the user: same profile and same
    SHA-256 as now, made by a person (the preview itself is admin only), without row errors
    and not expired. Re-validates the stored YAML and its SHA-256 as well. The screen with the
    columns, type rules, signs, ``ignore_rows`` and ``dedupe`` belongs to the interface.
    Idempotent for a verified profile. The caller commits.
    """
    _require_admin(actor)
    row = session.get(m.ImportProfile, profile_id)
    if row is None or row.archived_at is not None:
        raise ImportError_("E_PROFILE_NOT_FOUND")
    profile = ImportProfile.from_yaml(row.yaml)
    if profile.sha256() != row.sha256:
        raise ProfileError("E_PROFILE_INCONSISTENT", "sha256")
    if row.status is m.ProfileStatus.VERIFIED:
        return "verified"
    _require_trial(session, row, preview_batch_id)
    with acting_as(actor):
        row.status = m.ProfileStatus.VERIFIED
        row.verified_at = utc_now_text()
        row.verified_by = actor.id
        session.flush()
    return "verified"


def _require_trial(session: Session, row: m.ImportProfile, batch_id: int) -> None:
    batch = session.get(m.ImportBatch, batch_id)
    if (
        batch is None
        or batch.source is not m.BatchSource.PROFILE
        or batch.profile_id != row.id
        or batch.profile_sha256 != row.sha256
        or batch.status in (m.BatchStatus.EXPIRED,)
        or batch.created_by.startswith("system")
    ):
        raise ImportError_("E_PROFILE_TRIAL_REQUIRED")
    try:
        errors = int(json.loads(batch.counts).get("error", 1))
    except (ValueError, TypeError, AttributeError):
        errors = 1
    if errors:
        raise ImportError_("E_PROFILE_TRIAL_REQUIRED", "errors")


# --------------------------------------------------------------------------- export


def scan_for_export(profile: ImportProfile, holder_names: Sequence[str]) -> list[PersonalDataHit]:
    """Personal-data findings of a profile (key path and kind, never the value)."""
    return scan_personal_data(profile, holder_names)


def export_profile(
    profile: ImportProfile, holder_names: Sequence[str], *, confirm: bool = False
) -> tuple[str, list[PersonalDataHit]]:
    """Canonical YAML of ``profile`` and the personal-data findings (PER-I1, criterion 11).

    With findings the download needs ``confirm=True``; without it
    :class:`ExportNeedsConfirmation` carries the hits to show. Values are never logged.
    """
    hits = scan_for_export(profile, holder_names)
    if hits and not confirm:
        raise ExportNeedsConfirmation(hits)
    return profile.to_yaml(), hits
