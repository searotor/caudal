"""«Look for new profiles»: download, egress, storage and merge (THREAT_MODEL COM-D*)."""

from __future__ import annotations

import asyncio
import json
import stat
from pathlib import Path

import httpx
import pytest

from app.community.cache import CACHE_DIR, CACHE_FILE
from app.community.catalog import ListedEntry, MergedCatalog
from app.community.fetch import CATALOG_SOURCE, CatalogFetcher, CatalogFetchError, catalog_client
from app.community.index import MAX_ENTRIES, MAX_INDEX_BYTES, sha256_hex
from app.imports.catalog import CatalogNotFound
from app.prices.http import GuardedHttpClient
from app.prices.registry import allowed_hosts
from app.prices.types import ProviderError
from tests.community.fake import (
    HOST,
    META_C,
    NAME_A,
    PREFIX,
    PROFILE_C,
    REF_A,
    REF_C,
    FakeGitHub,
    image_root,
)
from tests.imports import catalog_fixtures as fx

NEWER_A = fx.PROFILE_A.replace("order: ascending", "order: descending")


class Env:
    def __init__(self, tmp_path: Path) -> None:
        self.data = tmp_path / "data"
        self.data.mkdir()
        self.root = image_root(tmp_path)
        self.github = FakeGitHub()
        self.catalog = MergedCatalog(self.data, self.root)
        self.fetcher = CatalogFetcher(self.catalog, self.github.client)

    def check(self) -> None:
        asyncio.run(self.fetcher.check())

    def fails(self, code: str) -> None:
        with pytest.raises(CatalogFetchError) as info:
            self.check()
        assert info.value.code == code

    @property
    def file(self) -> Path:
        return self.data / CACHE_DIR / CACHE_FILE

    def downloaded(self) -> dict[str, str]:
        rows = self.catalog.list()
        return {r.ref: r.sha256 for r in rows if isinstance(r, ListedEntry) and r.origin != "image"}

    def counts(self) -> tuple[int, int, int]:
        last = self.catalog.last_check
        assert last is not None
        return last.new, last.updated, last.rejected


@pytest.fixture
def env(tmp_path: Path) -> Env:
    return Env(tmp_path)


def seeded(env: Env) -> bytes:
    """A first good check with one new profile; returns the cache as written."""
    env.github.put(REF_C, PROFILE_C, META_C)
    env.check()
    assert env.counts() == (1, 0, 0)
    env.github.requests.clear()
    return env.file.read_bytes()


# --------------------------------------------------------------------------- the good path


def test_nothing_is_requested_until_asked(env: Env) -> None:
    env.catalog.list()
    env.catalog.reload()
    assert env.github.requests == []
    assert env.catalog.last_check is None


def test_download_stores_privately_and_sends_only_the_get(env: Env) -> None:
    env.github.put(REF_C, PROFILE_C, META_C)
    env.check()
    assert env.github.paths == ["index.json", f"{REF_C}/profile.yaml", f"{REF_C}/meta.yaml"]
    for request in env.github.requests:
        assert request.method == "GET"
        assert request.url.scheme == "https"
        assert request.url.host == "raw.githubusercontent.com"
        assert not request.url.query
        assert request.url.path.startswith("/searotor/caudal/main/profiles/community/")
        assert set(request.headers) <= {
            "host", "accept", "accept-encoding", "connection", "user-agent",
        }  # fmt: skip
        assert request.headers["user-agent"] == "Mozilla/5.0"
        assert request.content == b""
    assert stat.S_IMODE((env.data / CACHE_DIR).stat().st_mode) == 0o700
    assert stat.S_IMODE(env.file.stat().st_mode) == 0o600
    assert [p.name for p in (env.data / CACHE_DIR).iterdir()] == [CACHE_FILE]
    assert list(env.downloaded()) == [REF_C]
    # it survives a restart, validated again
    assert [r.ref for r in MergedCatalog(env.data, env.root).list()].count(REF_C) == 1


def test_files_already_here_are_not_fetched(env: Env) -> None:
    env.github.put(REF_A, fx.PROFILE_A)
    env.check()
    assert env.github.paths == ["index.json"]
    assert env.counts() == (0, 0, 0)
    assert env.downloaded() == {}  # same SHA-256: the image entry wins
    seeded(env)
    env.check()
    assert env.github.paths == ["index.json"]
    assert env.counts() == (0, 0, 0)


def test_another_version_is_listed_besides_the_image_one(env: Env) -> None:
    env.github.put(REF_A, NEWER_A)
    env.check()
    assert env.counts() == (0, 1, 0)
    rows = [r for r in env.catalog.list() if r.ref == REF_A]
    assert [r.origin for r in rows if isinstance(r, ListedEntry)] == ["image", "download"]
    shipped, newer = rows
    assert shipped.sha256 != newer.sha256
    # without the exact SHA-256 only the shipped one can be reached
    assert env.catalog.get(REF_A).entry.sha256 == shipped.sha256
    assert env.catalog.get(REF_A, newer.sha256).entry.sha256 == newer.sha256
    with pytest.raises(CatalogNotFound):
        env.catalog.get(REF_A, "0" * 64)


def test_a_download_only_entry_needs_its_sha(env: Env) -> None:
    seeded(env)
    with pytest.raises(CatalogNotFound):
        env.catalog.get(REF_C)
    assert env.catalog.get(REF_C, env.downloaded()[REF_C]).entry.ref == REF_C


def test_a_profile_withdrawn_from_the_index_leaves_the_cache(env: Env) -> None:
    seeded(env)
    env.github.files.clear()
    env.check()
    assert env.downloaded() == {}


def test_clear(env: Env) -> None:
    seeded(env)
    env.fetcher.clear()
    assert env.downloaded() == {}
    assert env.catalog.last_check is None
    assert not env.file.exists()
    assert env.github.requests == []
    env.fetcher.clear()  # twice is fine


# --------------------------------------------------------------------------- egress


def test_the_source_is_a_constant_and_the_only_host_of_this_client() -> None:
    assert CATALOG_SOURCE == (
        "raw.githubusercontent.com",
        "/searotor/caudal/main/profiles/community/",
    )

    async def run() -> None:
        async with catalog_client() as client:
            for host in ("github.com", "evil.example", f"{HOST}.evil.example", "127.0.0.1"):
                with pytest.raises(ProviderError) as info:
                    await client.get_bytes("community_catalog", host, "/x", max_bytes=10)
                assert info.value.code == "E_PROVIDER_HOST"
            for url in (f"http://{HOST}/x", f"https://{HOST}:8443/x", "https://evil.example/x"):
                with pytest.raises(ProviderError) as info:
                    await client._client.get(url)
                assert info.value.code == "E_PROVIDER_HOST"
        # and the price client cannot reach GitHub
        async with GuardedHttpClient(allowed_hosts()) as prices:
            for provider in allowed_hosts():
                with pytest.raises(ProviderError):
                    await prices.get_bytes(provider, HOST, "/x", max_bytes=10)

    asyncio.run(run())


@pytest.mark.parametrize("target", ["index.json", f"{REF_C}/profile.yaml"])
def test_redirects_are_not_followed(env: Env, target: str) -> None:
    before = seeded(env)
    env.github.put(REF_C, PROFILE_C.replace("Wibble", "Wobble"), META_C)
    env.github.overrides[target] = lambda _r: httpx.Response(
        302, headers={"Location": "https://evil.example/x"}
    )
    env.fails("E_CATALOG_FETCH_HTTP")
    assert env.file.read_bytes() == before
    assert all(r.url.host == HOST for r in env.github.requests)


@pytest.mark.parametrize("status", [403, 404, 429, 500])
def test_http_errors_change_nothing(env: Env, status: int) -> None:
    before = seeded(env)
    env.github.overrides["index.json"] = lambda _r: httpx.Response(status)
    env.fails("E_CATALOG_FETCH_HTTP")
    assert env.file.read_bytes() == before


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (httpx.ReadTimeout, "E_CATALOG_FETCH_TIMEOUT"),
        (httpx.ConnectError, "E_CATALOG_FETCH_NETWORK"),
    ],
)
def test_network_failures_change_nothing(env: Env, error: type[Exception], code: str) -> None:
    before = seeded(env)
    env.github.put(REF_A, NEWER_A)  # sorted first: the failure comes after a good file
    env.github.put(REF_C, PROFILE_C.replace("Wibble", "Wobble"), META_C)

    def boom(request: httpx.Request) -> httpx.Response:
        raise error("x", request=request)

    env.github.overrides[f"{REF_C}/profile.yaml"] = boom
    env.fails(code)
    assert env.file.read_bytes() == before


def test_the_whole_run_has_a_deadline(env: Env) -> None:
    async def slow(_request: httpx.Request) -> httpx.Response:
        await asyncio.sleep(5)
        return httpx.Response(200)

    def client() -> GuardedHttpClient:
        return GuardedHttpClient(
            {"community_catalog": frozenset({HOST})},
            transport=httpx.MockTransport(slow),
            pause=(0, 0),
            retries=0,
        )

    env.fetcher = CatalogFetcher(env.catalog, client, deadline=0.05)
    env.fails("E_CATALOG_FETCH_TIMEOUT")
    assert not env.file.exists()


def test_one_check_at_a_time(env: Env) -> None:
    async def run() -> None:
        gate = asyncio.Event()

        async def waiting(_request: httpx.Request) -> httpx.Response:
            await gate.wait()
            return httpx.Response(503)

        env.fetcher = CatalogFetcher(
            env.catalog,
            lambda: GuardedHttpClient(
                {"community_catalog": frozenset({HOST})},
                transport=httpx.MockTransport(waiting),
                pause=(0, 0),
                retries=0,
            ),
        )
        first = asyncio.create_task(env.fetcher.check())
        await asyncio.sleep(0.02)
        with pytest.raises(CatalogFetchError) as info:
            await env.fetcher.check()
        assert info.value.code == "E_CATALOG_FETCH_BUSY"
        with pytest.raises(CatalogFetchError) as info:
            env.fetcher.clear()
        assert info.value.code == "E_CATALOG_FETCH_BUSY"
        gate.set()
        with pytest.raises(CatalogFetchError):
            await first

    asyncio.run(run())


# --------------------------------------------------------------------------- hostile index


def _index(*entries: object, **extra: object) -> bytes:
    return json.dumps({"version": 1, "profiles": list(entries), **extra}).encode()


def _entry(ref: str, **change: object) -> dict[str, object]:
    good: dict[str, object] = {
        "ref": ref,
        "profile_sha256": "0" * 64,
        "profile_size": 10,
        "meta_sha256": "0" * 64,
        "meta_size": 10,
    }
    return {**good, **change}


@pytest.mark.parametrize(
    "ref",
    [
        "../x/y",
        "es/../ledger",
        "es/bank-a/..",
        "/etc/passwd",
        "//evil.example/a/b",
        "https://evil.example/a",
        "es\\bank\\ledger",
        "es/bank-a/%2e%2e",
        "es/%2e%2e%2fx/y",
        "\u0435s/bank-a/ledger",  # Cyrillic e
        "es/bank\u2215a/ledger",  # division slash
        "es/bank-a/led\u200bger",
        "es/bank-a/ledger/extra",
        "es/bank-a/ledger?x=1",
        "es/bank-a/ledger#x",
        "es/bank-a/ledger\n",
        "es/bank-a/ledger\x00",
        "ES/bank-a/ledger",
        "es/bank-a/" + "x" * 41,
        "",
    ],
)
def test_a_ref_outside_the_pattern_rejects_the_index(env: Env, ref: str) -> None:
    before = seeded(env)
    env.github.index = _index(env.github.entry(REF_C), _entry(ref))
    env.fails("E_CATALOG_INDEX")
    assert env.github.paths == ["index.json"]  # no URL was built from it
    assert env.file.read_bytes() == before


@pytest.mark.parametrize(
    "body",
    [
        b"",
        b"\xff\xfe\x00",
        b"not json",
        b"[]",
        b"null",
        b"[" * 100_000,
        b'{"version": 1, "version": 1, "profiles": []}',
        b'{"version": 2, "profiles": []}',
        b'{"version": 1.0, "profiles": []}',
        b'{"version": NaN, "profiles": []}',
        b"\xef\xbb\xbf" + _index(),
        _index(url="https://evil.example"),
        _index(_entry(REF_C, url="https://evil.example")),
        _index(_entry(REF_C), _entry(REF_C)),
        _index(_entry(REF_C, profile_sha256="abc")),
        _index(_entry(REF_C, profile_size=65_537)),
        _index(_entry(REF_C, meta_size=4_097)),
        _index(_entry(REF_C, profile_size="10")),
        _index(_entry(REF_C, profile_size=0)),
        _index(*[_entry(f"es/b/p{i}") for i in range(MAX_ENTRIES + 1)]),
        # within the per-entry limits, over 16 MiB together
        _index(*[_entry(f"es/b/p{i}", profile_size=65_536) for i in range(300)]),
    ],
    ids=lambda body: body[:40].decode("latin-1"),
)
def test_a_malformed_index_changes_nothing(env: Env, body: bytes) -> None:
    before = seeded(env)
    env.github.index = body
    env.fails("E_CATALOG_INDEX")
    assert env.github.paths == ["index.json"]
    assert env.file.read_bytes() == before


def test_an_oversize_index_is_refused(env: Env) -> None:
    before = seeded(env)
    env.github.index = _index() + b" " * MAX_INDEX_BYTES
    env.fails("E_CATALOG_FETCH_TOO_LARGE")
    assert env.file.read_bytes() == before


# --------------------------------------------------------------------------- hostile files


@pytest.mark.parametrize(
    "body",
    [
        PROFILE_C.encode() + b" " * 70_000,  # more than declared
        PROFILE_C.encode()[:-5],  # less
        PROFILE_C.replace("Wibble", "Wobble").encode(),  # same size, other content
    ],
    ids=["oversize", "truncated", "sha"],
)
def test_a_file_that_is_not_the_listed_one_is_dropped(env: Env, body: bytes) -> None:
    env.github.put(REF_C, PROFILE_C, META_C)
    env.github.overrides[f"{REF_C}/profile.yaml"] = lambda _r: httpx.Response(200, content=body)
    env.check()
    assert env.counts() == (0, 0, 1)
    assert env.downloaded() == {}


def test_a_dropped_entry_keeps_its_previous_copy(env: Env) -> None:
    seeded(env)
    kept = env.downloaded()
    env.github.put(REF_C, PROFILE_C.replace("Wibble", "Wobble"), META_C)
    env.github.overrides[f"{REF_C}/profile.yaml"] = lambda _r: httpx.Response(404)
    env.check()
    assert env.counts() == (0, 0, 1)
    assert env.downloaded() == kept


def test_a_non_utf8_file_is_dropped(env: Env) -> None:
    env.github.put(REF_C, PROFILE_C.encode("utf-16"), META_C)
    env.check()
    assert env.counts() == (0, 0, 1)


def test_a_downloaded_profile_cannot_take_another_name(env: Env) -> None:
    env.github.put(REF_C, fx.PROFILE_A.replace("Zorbland", "Wibble"), META_C)  # bank A's name
    env.github.put("es/bank-d/one", PROFILE_C.replace("Bank C", "Bank D"), META_C)
    shouted = PROFILE_C.replace("Invented Bank C", "INVENTED  bank d")
    env.github.put("es/bank-d/two", shouted, META_C)
    env.github.put("es/bank-e/one", PROFILE_C.replace("Bank C", "Bank E"), META_C)
    env.check()
    assert list(env.downloaded()) == ["es/bank-e/one"]
    assert env.counts() == (1, 0, 3)
    assert env.catalog.get(REF_A).profile.name == NAME_A


# --------------------------------------------------------------------------- the disk


def test_a_failed_write_keeps_the_old_cache(env: Env, monkeypatch: pytest.MonkeyPatch) -> None:
    before = seeded(env)
    env.github.put(REF_C, PROFILE_C.replace("Wibble", "Wobble"), META_C)

    def full(*_args: object) -> None:
        raise OSError(28, "no space")

    monkeypatch.setattr(Path, "replace", full)
    env.fails("E_CATALOG_CACHE")
    assert env.file.read_bytes() == before
    assert [p.name for p in env.file.parent.iterdir()] == [CACHE_FILE]


def test_a_linked_cache_folder_is_refused(env: Env, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / CACHE_FILE).write_text("keep", encoding="utf-8")
    (env.data / CACHE_DIR).symlink_to(outside)
    env.github.put(REF_C, PROFILE_C, META_C)
    env.fails("E_CATALOG_CACHE")
    with pytest.raises(CatalogFetchError):
        env.fetcher.clear()
    assert (outside / CACHE_FILE).read_text(encoding="utf-8") == "keep"


def test_a_tampered_cache_is_validated_again(env: Env, tmp_path: Path) -> None:
    good = json.loads(seeded(env))
    bad = json.loads(json.dumps(good))
    bad["entries"][0]["profile"] = "name: !!python/name:os.system\n"
    env.file.write_text(json.dumps(bad), encoding="utf-8")
    env.catalog.reload()
    assert env.downloaded() == {}
    bad = json.loads(json.dumps(good))
    bad["entries"][0]["ref"] = "../../etc"
    env.file.write_text(json.dumps(bad), encoding="utf-8")
    env.catalog.reload()
    assert env.downloaded() == {}
    for junk in (b"{", b"\xff", b"[" * 100_000):
        env.file.write_bytes(junk)
        env.catalog.reload()
        assert env.downloaded() == {}
        assert env.catalog.last_check is None
    elsewhere = tmp_path / "other.json"
    elsewhere.write_text(json.dumps(good), encoding="utf-8")
    env.file.unlink()
    env.file.symlink_to(elsewhere)
    env.catalog.reload()
    assert env.downloaded() == {}


def test_a_ref_naming_a_link_of_the_image_is_never_read(env: Env, tmp_path: Path) -> None:
    secret = tmp_path / "secret"
    secret.mkdir()
    (secret / "profile.yaml").write_text(PROFILE_C, encoding="utf-8")
    (secret / "meta.yaml").write_text(META_C, encoding="utf-8")
    (env.root / "es" / "bank-z").mkdir()
    (env.root / "es" / "bank-z" / "link").symlink_to(secret)
    env.catalog = MergedCatalog(env.data, env.root)
    assert env.catalog.local_files("es/bank-z/link") == []
    env.fetcher = CatalogFetcher(env.catalog, env.github.client)
    env.github.index = _index(
        _entry(
            "es/bank-z/link",
            profile_sha256=sha256_hex(PROFILE_C.encode()),
            profile_size=len(PROFILE_C.encode()),
            meta_sha256=sha256_hex(META_C.encode()),
            meta_size=len(META_C.encode()),
        )
    )
    env.check()
    assert env.counts() == (0, 0, 1)
    assert env.github.paths == ["index.json", "es/bank-z/link/profile.yaml"]
    assert PREFIX in env.github.requests[-1].url.path


@pytest.mark.parametrize("ref", [REF_C, "es/bank-a/other"])
def test_a_download_that_claims_another_shipped_sample_is_rejected(env: Env, ref: str) -> None:
    # the same match as the shipped bank A under another ref: it would take its files
    env.github.put(ref, fx.PROFILE_A.replace(NAME_A, "Invented Bank C - ledger"), META_C)
    env.check()
    assert env.counts() == (0, 0, 1)
    assert env.downloaded() == {}


def test_a_newer_version_of_a_shipped_ref_is_not_a_cross_match(env: Env) -> None:
    env.github.put(REF_A, NEWER_A)
    env.check()
    assert env.counts() == (0, 1, 0)


@pytest.mark.parametrize(
    ("profile", "meta"),
    [
        (PROFILE_C.replace("Bank C - ledger", "B\u0430nk C - ledger"), META_C),  # Cyrillic a
        (PROFILE_C, META_C.replace("Invented Bank C", "\u041cy Bank")),  # Cyrillic M
        (PROFILE_C, META_C.replace("Invented Bank C", "\uff2d\uff59 Bank")),  # full width
        (PROFILE_C, META_C.replace("Invented Bank C", "B\u03bfnk")),  # Greek omicron
    ],
)
def test_lookalike_texts_are_rejected(env: Env, profile: str, meta: str) -> None:
    env.github.put(REF_C, profile, meta)
    env.check()
    assert env.counts() == (0, 0, 1)
    assert env.downloaded() == {}


def test_ordinary_spanish_text_is_not_a_lookalike(env: Env) -> None:
    meta = META_C.replace("Invented ledger download", "Extracto n\u00ba 2\u2026 de la cuenta")
    env.github.put(REF_C, PROFILE_C, meta)
    env.check()
    assert env.counts() == (1, 0, 0)


def test_the_cache_is_read_on_first_use_not_when_the_application_starts(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    seeded(env)
    read: list[str] = []
    original = MergedCatalog.validate

    def spy(self: MergedCatalog, ref: str, profile: bytes, meta: bytes) -> object:
        read.append(ref)
        return original(self, ref, profile, meta)

    monkeypatch.setattr(MergedCatalog, "validate", spy)
    later = MergedCatalog(env.data, env.root)
    assert later.get(REF_A).entry.ref == REF_A  # image entries need no cache
    assert read == []
    assert REF_C in {e.ref for e in later.list()}
    assert read == [REF_C]
    later.list()
    assert read == [REF_C]
