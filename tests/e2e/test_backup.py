"""The screens of the copy and the restoration in a real browser, against the real process, which
starts again by itself (stage 5): from an installation to another one, in both modes."""

from __future__ import annotations

import contextlib
import re
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from app.auth.modes import Mode
from tests.backup.memory import fill
from tests.backup.process import PASSWORD, USER, Running
from tests.backup.support import COPY_PASSWORD
from tests.e2e.conftest import Watch, attach, chromium, watch  # noqa: F401 - fixtures
from tests.e2e.supervisor import PREFIX, ingress

pytestmark = [pytest.mark.slow, pytest.mark.e2e]

BANK = "Invented Bank"
WIDTHS = (390, 820, 1280, 1920)
HOME = "/institutions"


@contextlib.contextmanager
def new(root: Path, mode: Mode) -> Iterator[Running]:
    """An installation without data, with its first administrator."""
    with Running(root, mode) as app:
        app.first_admin()
        yield app


class Screen:
    """A page of one installation, as its mode shows it: through the proxy, or signing in."""

    def __init__(self, chromium: Any, app: Running, watch: Watch, *, script: bool = True) -> None:  # noqa: F811
        self.app, self.watch, self.script = app, watch, script
        self.base, address = "", app.url
        self.closing = contextlib.ExitStack()
        if app.mode is Mode.INGRESS:
            self.base, address = PREFIX, self.closing.enter_context(ingress(app.url))
        self.context = chromium.new_context(
            base_url=address, accept_downloads=True, java_script_enabled=script, locale="en"
        )
        self.closing.callback(self.context.close)
        self.context.set_default_timeout(30000)
        self.page = self.context.new_page()
        attach(self.page, watch)

    def __enter__(self) -> Screen:
        if not self.base:
            self.sign_in()
        return self

    def __exit__(self, *_error: object) -> None:
        self.watch.check()
        self.closing.close()

    def sign_in(self) -> None:
        self.page.goto("/login")
        self.page.fill("input[name=username]", USER)
        self.page.fill("input[name=password]", PASSWORD)
        self.page.click("button[type=submit]")
        if self.script:
            self.page.wait_for_url(lambda url: "/login" not in url)

    def go(self, path: str) -> None:
        self.page.goto(self.base + path)

    def fits(self) -> None:
        """No part of the page is wider than the screen, at any width."""
        for width in WIDTHS:
            self.page.set_viewport_size({"width": width, "height": 900})
            wide = self.page.evaluate(
                "document.documentElement.scrollWidth - document.documentElement.clientWidth"
            )
            assert wide <= 0, (self.page.url, width)

    def error(self) -> str:
        """The text of the error box, which is the one of a known code."""
        box = self.page.locator(".form-error:visible")
        box.wait_for()
        return str(box.inner_text())


@pytest.fixture(params=[Mode.STANDALONE, Mode.INGRESS], ids=lambda m: str(m.value), scope="module")
def source(request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """An installation with an account and enough movements for a copy of three pieces."""
    root = tmp_path_factory.mktemp("source") / "data"
    with new(root, request.param) as app:
        app.add_institution(BANK)
        app.add_account()
    fill(root / "caudal.db", 18)
    (root / "install_id").write_text("0123456789abcdef", "utf-8")  # it has published sensors
    (root.parent / "mode").write_text(request.param.value, "utf-8")
    return root


@pytest.fixture(scope="module")
def mode(source: Path) -> Mode:
    return Mode((source.parent / "mode").read_text("utf-8"))


@pytest.fixture(scope="module")
def copy(source: Path, mode: Mode, chromium: Any) -> Path:  # noqa: F811
    """Made and downloaded from the screen."""
    watch = Watch()  # noqa: F811
    with Running(source, mode) as app, Screen(chromium, app, watch) as screen:
        page = screen.page
        screen.go("/backup")
        screen.fits()
        page.fill("#backup-password", COPY_PASSWORD)
        page.check("#backup-show")
        assert page.get_attribute("#backup-password-again", "type") == "text"
        page.fill("#backup-password-again", COPY_PASSWORD + "x")
        if mode is Mode.INGRESS:
            page.fill("#backup-confirmation", "confirm")
        watch.expected.append("/backup/create")
        page.click("#backup-form button[type=submit]")
        assert screen.error()
        page.fill("#backup-password-again", COPY_PASSWORD)
        page.click("#backup-form button[type=submit]")
        page.wait_for_selector("#backup-ready")
        page.wait_for_function("document.activeElement.id === 'backup-ready-title'")
        assert re.match(r"1 .* 23[.,]0\d\d ", page.locator("#backup-ready dd").nth(2).inner_text())
        screen.fits()
        with page.expect_download() as download:
            page.click("#backup-ready a[download]")
        path = source.parent / "copy.caudal"
        download.value.save_as(path)
    assert path.stat().st_size > 2 * 8 * 2**20
    return path


def test_from_one_installation_to_another(
    copy: Path, mode: Mode, chromium: Any, watch: Watch, tmp_path: Path  # noqa: F811
) -> None:  # fmt: skip
    with new(tmp_path / "data", mode) as app, Screen(chromium, app, watch) as screen:
        page = screen.page
        pieces: list[str] = []
        page.on("request", lambda r: pieces.append(r.url) if r.url.endswith("/chunk") else None)
        screen.go("/backup/restore")
        screen.fits()
        page.set_input_files("#restore-input", copy)
        page.fill("#restore-password", "not the password")
        page.click("#restore-upload button[type=submit]")
        assert screen.error() == page.evaluate("window.caudal.error('E_BACKUP_OPEN', {})")
        assert len(pieces) == 3
        page.wait_for_timeout(1500)  # the wait after a failure
        page.fill("#restore-password", COPY_PASSWORD)
        page.click("#restore-upload button[type=submit]")
        page.wait_for_selector("#restore-review")
        assert len(pieces) == 3  # the file is not sent again
        assert page.evaluate("document.activeElement.id") == "restore-review-title"
        assert "2000" in page.locator("#restore-review dl").inner_text()  # of the first movement
        assert not page.is_visible("#restore-last")
        assert (page.locator("#restore-both").count() == 1) is (mode is Mode.INGRESS)
        screen.fits()
        page.click("#restore-next")
        assert page.evaluate("document.activeElement.id") == "restore-last-title"
        assert page.is_disabled("#restore-do")
        screen.fits()
        page.click("#restore-back")
        page.click("#restore-next")
        page.fill("#restore-word", "restore")
        # while it starts again, and in standalone everybody has been signed out
        watch.expected.append("/backup/status.json")
        page.click("#restore-do")
        page.wait_for_selector("#restore-done:visible", timeout=60000)
        assert page.evaluate("document.activeElement.id") == "restore-done-title"
        screen.fits()
        page.click("#restore-done a")
        if mode is Mode.STANDALONE:
            page.wait_for_url("**/login**")
            screen.sign_in()
        screen.go(HOME)
        assert page.get_by_text(BANK).count() >= 1
        screen.go("/backup/restore")  # not on top of what there is now
        assert page.locator("#restore-upload").count() == 0
        assert page.locator("#restore-full-title").count() == 1
        screen.fits()


def test_cancel_and_the_password_again(
    copy: Path, mode: Mode, chromium: Any, watch: Watch, tmp_path: Path  # noqa: F811
) -> None:  # fmt: skip
    with new(tmp_path / "data", mode) as app, Screen(chromium, app, watch) as screen:
        page = screen.page

        def open_copy() -> None:
            page.set_input_files("#restore-input", copy)
            page.fill("#restore-password", COPY_PASSWORD)
            page.click("#restore-upload button[type=submit]")
            page.wait_for_selector("#restore-review")

        screen.go("/backup/restore")
        open_copy()
        page.click("#restore-review button[form=restore-cancel]")
        page.wait_for_selector("#restore-upload")
        assert not list((app.root / "tmp").iterdir())
        open_copy()
        # more than five minutes later (only with users of its own is the password asked for)
        with contextlib.closing(sqlite3.connect(app.root / "caudal.db")) as conn:
            conn.execute("UPDATE user_session SET reauth_at = '2020-01-01T00:00:00.000Z'")
            conn.commit()
        if mode is Mode.STANDALONE:
            watch.expected.append("/backup/restore/confirm")
            page.click("#restore-next")
            page.fill("#restore-word", "RESTORE")
            page.click("#restore-do")
            page.wait_for_url("**/reauth**")
            page.fill("input[name=password]", PASSWORD)
            page.click("button[type=submit]")
            page.wait_for_selector("#restore-last:visible")  # back where it was


def test_without_javascript(
    mode: Mode, chromium: Any, watch: Watch, tmp_path: Path  # noqa: F811
) -> None:  # fmt: skip
    with new(tmp_path / "source", mode) as app:
        app.add_institution(BANK)
        app.add_account()
        app.make_copy(tmp_path / "small.caudal")
    with new(tmp_path / "data", mode) as app, Screen(chromium, app, watch, script=False) as screen:
        page = screen.page
        screen.go("/backup")
        for field in ("#backup-password", "#backup-password-again"):
            page.fill(field, COPY_PASSWORD)
        if mode is Mode.INGRESS:
            page.fill("#backup-confirmation", "confirm")
        page.click("#backup-form button[type=submit]")
        page.wait_for_selector("#backup-ready")
        screen.go("/backup/restore")
        for password in ("not the password", COPY_PASSWORD):
            page.wait_for_timeout(1500)
            page.set_input_files("#restore-input", tmp_path / "small.caudal")
            page.fill("#restore-password", password)
            page.click("#restore-upload button[type=submit]")
            page.wait_for_selector(".form-error:visible, #restore-review")
        page.fill("#restore-word", "RESTORE")
        page.press("#restore-word", "Enter")
        page.wait_for_selector("#restore-placing")
        app.wait_for_log("RESTORE_FINISHED")
        app.wait_until_up()
        if mode is Mode.STANDALONE:
            screen.sign_in()
        screen.go(HOME)
        assert page.get_by_text(BANK).count() >= 1
