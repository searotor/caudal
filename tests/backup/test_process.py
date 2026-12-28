"""The whole way with the real entry point: the process starts again by itself with the restored
installation, goes back if it cannot, and can be killed at any time (5.a, 5.c, 5.i)."""

from __future__ import annotations

import signal
from pathlib import Path

import pytest

from app.auth.modes import Mode
from app.backup import place
from tests.backup.process import PASSWORD, USER, Running
from tests.backup.support import COPY_PASSWORD

BANK = "Invented Bank"
MODES = pytest.mark.parametrize("mode", [Mode.INGRESS, Mode.STANDALONE], ids=lambda m: str(m.value))


@pytest.fixture(scope="module")
def copies(tmp_path_factory: pytest.TempPathFactory) -> dict[Mode, Path]:
    found = {}
    for mode in (Mode.INGRESS, Mode.STANDALONE):
        base = tmp_path_factory.mktemp("source")
        with Running(base / "data", mode) as source:
            source.first_admin()
            source.add_institution(BANK)
            source.add_account()
            source.make_copy(base / "copy.caudal")
        found[mode] = base / "copy.caudal"
    return found


def _other_password(app: Running) -> None:
    """The user of the target is another one, with the same name and another password."""
    r = app.post("/me/password", {"current": PASSWORD, "new": PASSWORD + " 2"})
    assert r.status_code == 200, r.text


@MODES
def test_restores_and_starts_again_by_itself(
    mode: Mode, tmp_path: Path, copies: dict[Mode, Path]
) -> None:
    with Running(tmp_path / "data", mode) as app:
        app.first_admin()
        if mode is Mode.STANDALONE:
            _other_password(app)
        app.send(copies[mode])
        assert app.institutions() == []
        app.confirm()
        app.wait_for_log("RESTORE_FINISHED")
        app.wait_until_up()
        assert app.process.poll() is None  # the same process: the container has not stopped
        if mode is Mode.STANDALONE:
            assert app.http.get("/institutions").status_code == 401  # everybody signs in again
            assert app.sign_in() == 200  # needs the pepper of the copy
        assert app.institutions() == [BANK]
        assert app.status()["outcome"] == "placed"
        names = {p.name for p in app.root.iterdir()}
        assert not {n for n in names if n.startswith("restore")}
        assert not list((app.root / "tmp").iterdir())
        log = app.log.read_text("utf-8")
        for secret in (COPY_PASSWORD, PASSWORD, USER, BANK, "Traceback"):
            assert secret not in log
        if mode is Mode.STANDALONE:
            assert app.sign_in(password=PASSWORD + " 2") == 401


@MODES
def test_goes_back_if_the_restored_one_does_not_start(
    mode: Mode, tmp_path: Path, copies: dict[Mode, Path]
) -> None:
    with Running(tmp_path / "data", mode, "--fails-with", BANK) as app:
        app.first_admin()
        mark = {"name": "Invented mark", "kind": "expense"}  # does not count as data
        r = app.post("/categories", mark)
        assert r.status_code == 201, r.text
        if mode is Mode.STANDALONE:
            _other_password(app)
        app.send(copies[mode])
        app.confirm()
        app.wait_for_log("RESTORE_UNDONE")
        app.wait_until_up()
        assert app.process.poll() is None
        if mode is Mode.STANDALONE:
            assert app.sign_in(password=PASSWORD + " 2") == 200
        assert app.institutions() == []
        assert "Invented mark" in app.http.get("/categories").text
        assert app.status()["outcome"] == "undone"
        assert not list(app.root.glob("restore*"))


@pytest.mark.parametrize(
    ("when", "at", "expected"),
    [("before", 1, []), ("before", 5, []), ("after", 1, [BANK]), ("after", 4, [BANK]),
     ("after", 8, [BANK])],
)  # fmt: skip
def test_killed_while_it_restores(
    when: str, at: int, expected: list[str], tmp_path: Path, copies: dict[Mode, Path]
) -> None:
    """``test_cut.py`` goes through every step; here some of them in the real application."""
    mode = Mode.STANDALONE
    with Running(tmp_path / "data", mode, "--dies", when, str(at)) as app:
        app.first_admin()
        app.send(copies[mode])
        app.confirm()
        assert app.wait_until_dead() == -signal.SIGKILL
    with Running(tmp_path / "data", mode) as app:
        assert app.sign_in() == 200
        assert app.institutions() == expected
        assert not list(app.root.glob("restore*"))


def test_killed_at_every_start_of_the_restored_one(
    tmp_path: Path, copies: dict[Mode, Path]
) -> None:
    """Too little memory for it: nobody can tell it from a power cut, so it tries three times."""
    mode, options = Mode.STANDALONE, ("--too-large",)
    with Running(tmp_path / "data", mode, *options) as app:
        app.first_admin()
        app.send(copies[mode])
        app.confirm()
        assert app.wait_until_dead() == -signal.SIGKILL
    for _ in range(place.MOST_STARTS - 1):
        with Running(tmp_path / "data", mode, *options, up=False) as app:
            assert app.wait_until_dead() == -signal.SIGKILL
    with Running(tmp_path / "data", mode) as app:
        assert app.sign_in() == 200
        assert app.institutions() == []
        assert app.status()["outcome"] == "undone"
        assert not list(app.root.glob("restore*"))
