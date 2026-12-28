"""The key files: private after a restoration, and a copy that is made though the one of the price
providers cannot be used."""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from pathlib import Path

import pytest

from app.auth.modes import Mode
from app.backup import provider_keys
from app.backup.format import MAX_PROVIDER_KEYS_BYTES
from tests.backup import support as sup

GOOD = b'{"keys": {}}'
PRIVATE = ("secret.key", "pepper.key", "provider_keys.json", "caudal.db")


def modes(root: Path) -> dict[str, int]:
    return {name: stat.S_IMODE((root / name).stat().st_mode) for name in PRIVATE}


@pytest.mark.parametrize("mode", [Mode.INGRESS, Mode.STANDALONE], ids=lambda m: str(m.value))
def test_a_restoration_leaves_them_private(mode: Mode, tmp_path: Path) -> None:
    source = sup.installation(tmp_path / "source", mode, data=True)
    keys = tmp_path / "source" / "provider_keys.json"
    keys.write_bytes(GOOD)
    keys.chmod(0o664)  # more than it should: it goes in the copy all the same
    data = sup.make_copy(source)
    source.services.engine.dispose()
    target = sup.installation(tmp_path / "target", mode)
    assert sup.check(target, sup.send(target, data)) is None
    for file in (tmp_path / "target" / "tmp").iterdir():  # as if somebody had opened them
        file.chmod(0o666)
    sup.confirm(target)
    target.services.engine.dispose()
    for file in (tmp_path / "target" / "restore" / "new").iterdir():
        assert stat.S_IMODE(file.stat().st_mode) == 0o600
        file.chmod(0o644)
    sup.reopen(tmp_path / "target", mode).state.services.engine.dispose()
    assert modes(tmp_path / "target") == dict.fromkeys(PRIVATE, 0o600)
    assert (tmp_path / "target" / "provider_keys.json").read_bytes() == GOOD


def test_a_key_that_stays_is_private_too(tmp_path: Path) -> None:
    """From Home Assistant to users with a password, whose key stays."""
    source = sup.installation(tmp_path / "source", Mode.INGRESS, data=True)
    data = sup.make_copy(source)
    source.services.engine.dispose()
    target = sup.installation(tmp_path / "target", Mode.STANDALONE)
    sup.restore(target, data)
    pepper = tmp_path / "target" / "pepper.key"
    before = pepper.read_bytes()
    pepper.chmod(0o640)
    sup.reopen(tmp_path / "target", Mode.STANDALONE).state.services.engine.dispose()
    assert (pepper.read_bytes(), stat.S_IMODE(pepper.stat().st_mode)) == (before, 0o600)


DAMAGED: dict[str, Callable[[Path], object]] = {
    "text": lambda p: p.write_bytes(b"not json"),
    "empty": lambda p: p.write_bytes(b""),
    "another provider": lambda p: p.write_bytes(b'{"keys": {"invented": {"key": "x"}}}'),
    "date": lambda p: p.write_bytes(
        b'{"keys": {"eodhd": {"key": "invented-key-01", "set_at": "yesterday"}}}'
    ),
    "too large": lambda p: p.write_bytes(GOOD + b" " * MAX_PROVIDER_KEYS_BYTES),
    "link": lambda p: p.symlink_to(p.with_name("secret.key")),
    "folder": lambda p: p.mkdir(),
    "pipe": lambda p: os.mkfifo(p),
    "unreadable": lambda p: (p.write_bytes(GOOD), p.chmod(0)),
}


@pytest.mark.parametrize("damage", DAMAGED)
def test_a_damaged_one_is_not_used(damage: str, tmp_path: Path) -> None:
    if damage == "unreadable" and os.geteuid() == 0:
        pytest.skip("root reads everything")
    DAMAGED[damage](tmp_path / "provider_keys.json")
    assert provider_keys.read(tmp_path) is None


@pytest.mark.parametrize("mode", [Mode.INGRESS, Mode.STANDALONE], ids=lambda m: str(m.value))
def test_the_copy_is_made_without_a_damaged_one_and_says_so(mode: Mode, tmp_path: Path) -> None:
    h = sup.installation(tmp_path / "source", mode, data=True)
    page = {"Accept": "text/html"}
    sup.make_copy(h)  # no keys at all: nothing to tell
    assert "alert-warning" not in h.call("admin", "GET", "/backup", headers=page).text
    (tmp_path / "source" / "provider_keys.json").write_bytes(b"not json")
    data = sup.make_copy(h)
    told = h.call("admin", "GET", "/backup", headers={"Accept": "application/json"}).json()
    assert told["made"]["keys_left_out"] is True
    assert "alert-warning" in h.call("admin", "GET", "/backup", headers=page).text
    sup.make_copy(h, provider_keys=False)  # not asked for: nothing to tell either
    told = h.call("admin", "GET", "/backup", headers={"Accept": "application/json"}).json()
    assert told["made"]["keys_left_out"] is False
    h.services.engine.dispose()
    target = sup.installation(tmp_path / "target", mode)
    sup.restore(target, data)
    sup.reopen(tmp_path / "target", mode).state.services.engine.dispose()
    assert not (tmp_path / "target" / "provider_keys.json").exists()
