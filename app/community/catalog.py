"""The catalog the application shows: the one of the image plus the downloaded one.

An image entry wins over a downloaded one with the same profile. A downloaded entry with another
SHA-256 is listed **besides** it, and adding it needs that SHA-256 in the request: what the
administrator saw is what is added, even if the cache changed in between. Nothing here adds,
replaces or verifies anything by itself.

A downloaded entry also has to stay away from the files of the image: one that would be proposed
for the sample of another shipped ``ref`` is rejected (the cross check of the catalog CI, COM-S1;
downloaded samples do not exist, so downloaded entries are not crossed with each other).

The cache is read and validated on first use (the catalog page, adding, a check), never while the
application starts: its size is set by the origin, and a restart must not wait for it.
"""

from __future__ import annotations

import builtins
import contextlib
import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Final, Literal

from sqlalchemy.orm import Session

from app.community.cache import CatalogCache, LastCheck
from app.community.validate import EntryRejected, name_key, validate_entry
from app.core.types import Actor
from app.imports.catalog import AddResult, CatalogItem, CatalogNotFound, ProfileCatalog, valid_ref
from app.imports.catalog_ci import proposes, sample_of
from app.imports.community import build_binary
from app.imports.types import CatalogEntry

Origin = Literal["image", "download"]


@dataclass(frozen=True, slots=True)
class ListedEntry(CatalogEntry):
    origin: Origin = "image"


def _listed(item: CatalogItem, origin: Origin) -> ListedEntry:
    values = {f.name: getattr(item.entry, f.name) for f in fields(CatalogEntry)}
    return ListedEntry(**values, origin=origin)


class MergedCatalog(ProfileCatalog):
    """:class:`ProfileCatalog` of the image plus the entries of ``<data>/catalog-cache``."""

    def __init__(self, data_dir: Path, root: Path | None = None) -> None:
        super().__init__(root)
        self.cache: Final = CatalogCache(data_dir)
        self._downloaded: Mapping[str, CatalogItem] = {}
        self._texts: Mapping[str, tuple[str, str]] = {}
        self._last: LastCheck | None = None
        self._samples: Mapping[str, bytes] | None = None
        self._loaded = False
        self._lock: Final = threading.RLock()

    # ------------------------------------------------------------------ the downloaded part

    def ensure_loaded(self) -> None:
        """Read the cache if nothing has done it yet."""
        if not self._loaded:
            with self._lock:
                if not self._loaded:
                    self.reload()

    def reload(self) -> None:
        """Read the cache again, validating every entry as if it had just been downloaded."""
        with self._lock:
            self._reload()
            self._loaded = True

    def validate(self, ref: str, profile_data: bytes, meta_data: bytes) -> CatalogItem:
        """:func:`validate_entry` plus the cross check with the samples of the image."""
        item = validate_entry(ref, profile_data, meta_data)
        try:
            claims = any(
                proposes(item.profile, sample)
                for other, sample in self._image_samples().items()
                if other != ref
            )
        except Exception as exc:  # noqa: BLE001 - hostile profile: reject, never crash
            raise EntryRejected(type(exc).__name__) from None
        if claims:
            raise EntryRejected("cross match")
        return item

    def _image_samples(self) -> Mapping[str, bytes]:
        if self._samples is None:
            samples: dict[str, bytes] = {}
            for ref, item in self._index.items():
                with contextlib.suppress(OSError, ValueError, OverflowError):
                    sample = sample_of(self._root / ref, item.profile, build_binary)
                    if sample is not None:
                        samples[ref] = sample
            self._samples = samples
        return self._samples

    def _reload(self) -> None:
        cached = self.cache.read()
        items: dict[str, CatalogItem] = {}
        for entry in cached.entries if cached is not None else []:
            try:
                items[entry.ref] = self.validate(
                    entry.ref, entry.profile.encode("utf-8"), entry.meta.encode("utf-8")
                )
            except (EntryRejected, UnicodeEncodeError):
                continue
        self._downloaded = self.without_name_clashes(items)
        entries = cached.entries if cached is not None else []
        self._texts = {e.ref: (e.profile, e.meta) for e in entries if e.ref in items}
        self._last = cached.last if cached is not None else None

    @property
    def last_check(self) -> LastCheck | None:
        self.ensure_loaded()
        return self._last

    def without_name_clashes(self, items: Mapping[str, CatalogItem]) -> dict[str, CatalogItem]:
        """A downloaded profile cannot take the name of another ref, of the image or downloaded."""
        reserved = {name_key(i.profile.name): ref for ref, i in self._index.items()}
        holders: dict[str, list[str]] = {}
        for ref, item in items.items():
            holders.setdefault(name_key(item.profile.name), []).append(ref)
        return {
            ref: item
            for ref, item in items.items()
            if len(holders[name_key(item.profile.name)]) == 1
            and reserved.get(name_key(item.profile.name), ref) == ref
        }

    def known(self, ref: str) -> frozenset[str]:
        """The SHA-256 (canonical profile) of every version of ``ref`` already offered."""
        self.ensure_loaded()
        both = (self._index.get(ref), self._downloaded.get(ref))
        return frozenset(item.entry.sha256 for item in both if item is not None)

    def local_files(self, ref: str) -> Sequence[tuple[bytes, bytes]]:
        """``(profile.yaml, meta.yaml)`` of ``ref`` already on this machine, to avoid fetching
        a file that has not changed."""
        self.ensure_loaded()
        found: builtins.list[tuple[bytes, bytes]] = []
        cached = self._texts.get(ref)
        if cached is not None:
            found.append((cached[0].encode("utf-8"), cached[1].encode("utf-8")))
        if ref in self._index:  # a ref of the scanned image, never one that only came from outside
            folder = self._root / ref
            with contextlib.suppress(OSError):
                found.append(
                    ((folder / "profile.yaml").read_bytes(), (folder / "meta.yaml").read_bytes())
                )
        return found

    def cached_entry(self, ref: str) -> tuple[str, str] | None:
        """The validated files of ``ref`` in the cache."""
        self.ensure_loaded()
        return self._texts.get(ref)

    # ------------------------------------------------------------------ public API

    def list(self) -> Sequence[CatalogEntry]:
        """Image entries and the downloaded ones that differ, sorted by ``ref``."""
        self.ensure_loaded()
        rows = [_listed(item, "image") for item in self._index.values()]
        for ref, item in self._downloaded.items():
            shipped = self._index.get(ref)
            if shipped is None or shipped.entry.sha256 != item.entry.sha256:
                rows.append(_listed(item, "download"))
        return sorted(rows, key=lambda r: (r.ref, r.origin != "image"))

    def get(self, ref: str, sha256: str | None = None) -> CatalogItem:
        """Without ``sha256``, only the image entry: a downloaded one has to be named exactly."""
        if not valid_ref(ref):
            raise CatalogNotFound
        candidates: builtins.list[CatalogItem | None] = [self._index.get(ref)]
        if sha256 is not None:
            self.ensure_loaded()
            candidates.append(self._downloaded.get(ref))
        for item in candidates:
            if item is not None and sha256 in (None, item.entry.sha256):
                return item
        raise CatalogNotFound

    def add_to_installation(
        self, session: Session, ref: str, actor: Actor, sha256: str | None = None
    ) -> AddResult:
        item = self.get(ref, sha256)
        # the base rules (unverified, never replaces), applied to exactly the chosen version
        chosen = ProfileCatalog.__new__(ProfileCatalog)
        chosen._index = {ref: item}
        return chosen.add_to_installation(session, ref, actor)
