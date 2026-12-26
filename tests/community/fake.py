"""A fake GitHub for the catalog download: invented files only, every request recorded."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import httpx

from app.community.fetch import CATALOG_SOURCE
from app.community.index import sha256_hex
from app.prices.http import GuardedHttpClient
from tests.imports import catalog_fixtures as fx

HOST, PREFIX = CATALOG_SOURCE
REF_A = "es/bank-a/ledger"
REF_C = "es/bank-c/ledger"
NAME_A = "Invented Bank A - ledger"

PROFILE_C = fx.PROFILE_A.replace(NAME_A, "Invented Bank C - ledger").replace("Zorbland", "Wibble")
META_C = fx.META.replace("Invented Bank A", "Invented Bank C")

Override = Callable[[httpx.Request], httpx.Response]


class FakeGitHub:
    """Files by ref plus the index that lists them (rebuilt on each request unless fixed)."""

    def __init__(self) -> None:
        self.files: dict[str, tuple[bytes, bytes]] = {}
        self.index: bytes | None = None
        self.overrides: dict[str, Override] = {}
        self.requests: list[httpx.Request] = []

    def put(self, ref: str, profile: str | bytes, meta: str | bytes = fx.META) -> None:
        self.files[ref] = (_bytes(profile), _bytes(meta))

    def entry(self, ref: str) -> dict[str, object]:
        profile, meta = self.files[ref]
        return {
            "ref": ref,
            "profile_sha256": sha256_hex(profile),
            "profile_size": len(profile),
            "meta_sha256": sha256_hex(meta),
            "meta_size": len(meta),
        }

    def index_bytes(self) -> bytes:
        if self.index is not None:
            return self.index
        entries = [self.entry(ref) for ref in sorted(self.files)]
        return json.dumps({"version": 1, "profiles": entries}).encode()

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path.removeprefix(PREFIX)
        if path in self.overrides:
            return self.overrides[path](request)
        if path == "index.json":
            return httpx.Response(200, content=self.index_bytes())
        ref, _, name = path.rpartition("/")
        if ref in self.files and name in ("profile.yaml", "meta.yaml"):
            return httpx.Response(200, content=self.files[ref][name == "meta.yaml"])
        return httpx.Response(404)

    @property
    def paths(self) -> list[str]:
        return [r.url.path.removeprefix(PREFIX) for r in self.requests]

    def client(self) -> GuardedHttpClient:
        return GuardedHttpClient(
            {"community_catalog": frozenset({HOST})},
            transport=httpx.MockTransport(self.handle),
            pause=(0, 0),
            retries=0,
        )


def _bytes(value: str | bytes) -> bytes:
    return value.encode() if isinstance(value, str) else value


def image_root(tmp_path: Path) -> Path:
    """The catalog shipped in the image: bank A and bank B."""
    root = tmp_path / "image"
    root.mkdir()
    fx.write_a(root)
    fx.write_b(root)
    return root
