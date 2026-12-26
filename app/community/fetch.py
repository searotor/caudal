"""Download the community catalog, only when an administrator asks (SPEC 6.5, 7.1).

The source is a constant: no setting, environment variable or request can change it. Only the
index, ``profile.yaml`` and ``meta.yaml`` are asked for, with a plain ``GET`` that carries no
data of the installation. The client is its own :class:`GuardedHttpClient` whose allow list is
this single host; the price client cannot reach it, and this one cannot reach the providers.

A run either replaces the cache completely or leaves it untouched. An entry that does not pass is
counted, never offered, and the copy already cached of that ref (which did pass) is kept.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Callable
from typing import Final

from app.community.catalog import MergedCatalog
from app.community.index import (
    INDEX_NAME,
    MAX_INDEX_BYTES,
    MAX_TOTAL_BYTES,
    META_NAME,
    PROFILE_NAME,
    IndexEntry,
    IndexInvalid,
    parse_index,
    sha256_hex,
)
from app.community.validate import EntryRejected
from app.db.types import utc_now_text
from app.imports.catalog import CatalogItem
from app.logging import log_event
from app.prices.http import GuardedHttpClient
from app.prices.types import ProviderError

# TO CONFIRM when the public repository is created (docs/RELEASE.md). Changing it is a code
# change, reviewed like any other.
CATALOG_SOURCE: Final = (
    "raw.githubusercontent.com",
    "/searotor/caudal/main/profiles/community/",
)
_CLIENT_NAME: Final = "community_catalog"
DEADLINE_SECONDS: Final = 120.0

log = logging.getLogger(__name__)


class CatalogFetchError(Exception):
    """A closed ``E_CATALOG_*`` code; never text received from the network."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def catalog_client() -> GuardedHttpClient:
    host, _prefix = CATALOG_SOURCE
    return GuardedHttpClient(
        {_CLIENT_NAME: frozenset({host})}, pause=(0.05, 0.2), retries=1, max_bytes=MAX_INDEX_BYTES
    )


def _error_code(provider_code: str) -> str:
    if provider_code == "E_PROVIDER_TIMEOUT":
        return "E_CATALOG_FETCH_TIMEOUT"
    if provider_code == "E_PROVIDER_TOO_LARGE":
        return "E_CATALOG_FETCH_TOO_LARGE"
    if provider_code in ("E_PROVIDER_NETWORK", "E_PROVIDER_HOST", "E_PROVIDER_INTERNAL"):
        return "E_CATALOG_FETCH_NETWORK"
    return "E_CATALOG_FETCH_HTTP"  # redirect, any status other than 200, odd encoding


class CatalogFetcher:
    """One operation on the cache at a time (a check or a clear)."""

    def __init__(
        self,
        catalog: MergedCatalog,
        client: Callable[[], GuardedHttpClient] = catalog_client,
        deadline: float = DEADLINE_SECONDS,
    ) -> None:
        self._catalog = catalog
        self._client = client
        self._deadline = deadline
        self._lock = threading.Lock()

    async def check(self) -> None:
        """Fetch, validate and store. Raises :class:`CatalogFetchError`."""
        if not self._lock.acquire(blocking=False):
            raise CatalogFetchError("E_CATALOG_FETCH_BUSY")
        try:
            code: str | None = None
            try:
                async with asyncio.timeout(self._deadline):
                    downloaded = await self._download()
                # outside the deadline: a write is never abandoned half way through a report
                await asyncio.to_thread(self._store, *downloaded)
            except TimeoutError:
                code = "E_CATALOG_FETCH_TIMEOUT"
            except ProviderError as exc:
                code = _error_code(exc.code)
            except IndexInvalid:
                code = "E_CATALOG_INDEX"
            except OSError:
                code = "E_CATALOG_CACHE"
            except CatalogFetchError as exc:
                code = exc.code
            if code is not None:
                log_event(log, logging.WARNING, "CATALOG_CHECK_FAILED", reason=code)
                raise CatalogFetchError(code)
        finally:
            self._lock.release()

    def clear(self) -> None:
        if not self._lock.acquire(blocking=False):
            raise CatalogFetchError("E_CATALOG_FETCH_BUSY")
        try:
            try:
                self._catalog.cache.clear()
            except OSError:
                raise CatalogFetchError("E_CATALOG_CACHE") from None
            self._catalog.reload()
        finally:
            self._lock.release()

    async def _download(
        self,
    ) -> tuple[list[IndexEntry], dict[str, CatalogItem], dict[str, tuple[str, str]]]:
        host, prefix = CATALOG_SOURCE
        await asyncio.to_thread(self._catalog.ensure_loaded)  # not on the event loop
        async with self._client() as http:
            body = await http.get_bytes(
                _CLIENT_NAME, host, prefix + INDEX_NAME, max_bytes=MAX_INDEX_BYTES
            )
            index = parse_index(body)  # every ref is validated before any other URL is built

            async def file(ref: str, name: str, sha: str, size: int) -> bytes:
                try:
                    data = await http.get_bytes(
                        _CLIENT_NAME, host, f"{prefix}{ref}/{name}", max_bytes=size
                    )
                except ProviderError as exc:
                    if exc.code in ("E_PROVIDER_TOO_LARGE", "E_PROVIDER_NOT_FOUND"):
                        raise EntryRejected(exc.code) from None
                    raise
                if len(data) != size or sha256_hex(data) != sha:
                    raise EntryRejected("sha256")
                return data

            async def fetch(entry: IndexEntry) -> CatalogItem:
                for profile, meta in self._catalog.local_files(entry.ref):
                    if (
                        sha256_hex(profile) == entry.profile_sha256
                        and sha256_hex(meta) == entry.meta_sha256
                    ):
                        break
                else:
                    profile = await file(
                        entry.ref, PROFILE_NAME, entry.profile_sha256, entry.profile_size
                    )
                    meta = await file(entry.ref, META_NAME, entry.meta_sha256, entry.meta_size)
                item = await asyncio.to_thread(self._catalog.validate, entry.ref, profile, meta)
                texts[entry.ref] = (profile.decode("utf-8"), meta.decode("utf-8"))
                return item

            texts: dict[str, tuple[str, str]] = {}
            items: dict[str, CatalogItem] = {}
            for entry in index.profiles:
                try:
                    items[entry.ref] = await fetch(entry)
                except EntryRejected:
                    continue
        return index.profiles, items, texts

    def _store(
        self,
        listed: list[IndexEntry],
        items: dict[str, CatalogItem],
        texts: dict[str, tuple[str, str]],
    ) -> None:
        catalog = self._catalog
        fetched = frozenset(items)
        # a listed ref that failed keeps its previous, already validated copy
        for entry in listed:
            if entry.ref in items:
                continue
            old = catalog.cached_entry(entry.ref)
            if old is None:
                continue
            try:
                items[entry.ref] = catalog.validate(entry.ref, old[0].encode(), old[1].encode())
            except (EntryRejected, UnicodeEncodeError):
                continue
            texts[entry.ref] = old
        final = catalog.without_name_clashes(items)
        accepted = fetched & frozenset(final)
        new = updated = 0
        for ref in accepted:
            known = catalog.known(ref)
            if not known:
                new += 1
            elif final[ref].entry.sha256 not in known:
                updated += 1
        if sum(len(p.encode()) + len(m.encode()) for p, m in (texts[r] for r in final)) > (
            MAX_TOTAL_BYTES
        ):
            raise CatalogFetchError("E_CATALOG_FETCH_TOO_LARGE")
        rejected = len(listed) - len(accepted)
        catalog.cache.write(
            {
                "version": 1,
                "last": {
                    "checked_at": utc_now_text(),
                    "new": new,
                    "updated": updated,
                    "rejected": rejected,
                },
                "entries": [
                    {"ref": ref, "profile": texts[ref][0], "meta": texts[ref][1]}
                    for ref in sorted(final)
                ],
            }
        )
        catalog.reload()
        log_event(log, logging.INFO, "CATALOG_CHECKED", new=new, updated=updated, rejected=rejected)
