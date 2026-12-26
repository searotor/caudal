"""Fixtures shared by the page tests of the data screens (imports, profiles, reconciliation,
cashflow, categories, planned expenses, prices, first steps): the whole demo in both modes."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from datetime import date
from typing import Any

import pytest

from app.auth.modes import Mode
from tests.api.conftest import Harness, build_harness
from tests.integration.conftest import baseline, phase4_demo  # noqa: F401 - fixtures

TODAY = date(2026, 1, 15)
HTML = {"Accept": "text/html"}
JSON = {"Accept": "application/json"}


@pytest.fixture(scope="module", params=[Mode.INGRESS, Mode.STANDALONE], ids=["ha", "sa"])
def demo(
    request: pytest.FixtureRequest,
    baseline: Any,  # noqa: F811
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Harness]:
    h = build_harness(
        tmp_path_factory.mktemp("web-data") / "data",
        request.param,
        db_source=baseline.root / "caudal.db",
        app_options={"today": lambda: TODAY},
    )
    yield h
    h.services.engine.dispose()


def get_html(h: Harness, who: str, path: str) -> Any:
    return h.call(who, "GET", path, headers=HTML)


def set_locale(h: Harness, locale: str) -> None:
    """Switch the interface language of every identity (Ingress: the default; SA: each user)."""
    from app.db import models as m

    if h.mode is Mode.INGRESS:
        r = h.call("admin", "POST", "/settings", json_body={"default_locale": locale})
        assert r.status_code == 200, r.text
        return
    with h.services.factory.begin() as session:
        for user in session.query(m.AppUser):
            user.locale = m.Locale(locale)


@contextlib.contextmanager
def english(h: Harness) -> Iterator[None]:
    """The interface in English for a test that asserts source strings; Spanish is restored."""
    set_locale(h, "en")
    try:
        yield
    finally:
        set_locale(h, "es")


@pytest.fixture
def in_english(request: pytest.FixtureRequest) -> Iterator[None]:
    """Use with ``@pytest.mark.usefixtures("in_english")`` on a test that asserts source strings."""
    name = "demo" if "demo" in request.fixturenames else "catalog_app"
    with english(request.getfixturevalue(name)):
        yield
