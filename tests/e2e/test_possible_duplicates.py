"""Two questions Caudal asks instead of deciding: a possible duplicate and a similar category."""

from __future__ import annotations

import os
from types import SimpleNamespace
from typing import Any

import pytest
from sqlalchemy import select

from app.db import models as m
from tests.e2e.conftest import Server, Watch, sign_in
from tests.e2e.test_accessibility import VENDOR, _violations
from tests.imports.service_support import add_profile
from tests.imports.test_grid_service import CASH, HEAD

pytestmark = [pytest.mark.slow, pytest.mark.e2e]
JSON = {"Accept": "application/json"}


@pytest.fixture
def admin(page: Any, server: Server, watch: Watch) -> Any:
    server.set_locale("es")
    page.add_init_script(path=str(VENDOR / "axe.min.js"))
    sign_in(page, server)
    return page


def _shot(page: Any, name: str) -> None:
    folder = os.environ.get("CAUDAL_SHOTS")
    if folder:  # only to look at them
        page.screenshot(path=f"{folder}/{name}.png", full_page=True)


def _upload(server: Server, profile: int, account: int, *rows: str) -> int:
    r = server.harness.call(
        "admin", "POST", "/import/upload",
        data={"profile_id": str(profile), "account_id": str(account)},
        files={"file": ("c.csv", (HEAD + "".join(rows)).encode(), "text/csv")}, headers=JSON,
    )  # fmt: skip
    assert r.status_code == 200, r.text
    return int(r.json()["batch_id"])


def test_possible_duplicates_are_decided_one_by_one_and_together(
    admin: Any, server: Server, watch: Watch
) -> None:
    h, page = server.harness, admin
    env: Any = SimpleNamespace(factory=h.services.factory)
    profile = add_profile(env, CASH, name_suffix=" E2E")
    accounts = page.request.get("/accounts", headers=JSON).json()["accounts"]
    account = next(a["id"] for a in accounts if a["type"] == "current" and a["cash_tracking"])
    old = [f"{d:02}/02/2019;Transferencia de Zorb. Motivo: cuota {d};-12,50\n" for d in range(1, 5)]
    first = _upload(server, profile, account, *old)
    page.goto(f"/import/{first}")
    with page.expect_navigation():
        page.click('[data-action="confirm"]')
    second = _upload(server, profile, account, *[x.replace(". ", " ").upper() for x in old])
    page.goto(f"/import/{second}")
    page.wait_for_load_state("networkidle")
    card = page.locator("#import-possible")
    assert card.locator("[data-undecided]").count() == 4
    assert page.locator('[data-action="confirm"]').is_disabled()
    assert _violations(page) == []
    _shot(page, "duplicados")
    with page.expect_navigation():
        card.locator('[data-action="possible"][data-field="distinct_rows"]').first.click()
    assert card.locator("[data-undecided]").count() == 3
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate(
        "document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1"
    )
    _shot(page, "duplicados-movil")
    page.set_viewport_size({"width": 1280, "height": 900})
    with page.expect_navigation():
        card.locator('[data-action="possible-all"][data-field="same_rows"]').click()
    assert card.locator("[data-undecided]").count() == 0
    assert card.get_by_text("Omitido, es el mismo").count() == 3
    with page.expect_navigation():
        page.click('[data-action="confirm"]')
    page.locator("#import-result").wait_for()
    with h.services.factory() as s:
        stored = s.scalars(
            select(m.Movement.description).where(m.Movement.import_batch_id == second)
        ).all()
    assert [(text or "")[:13] for text in stored] == ["TRANSFERENCIA"]
    # the next statement skips them by memory, and a wrong answer can be corrected there
    third = _upload(server, profile, account, *[x.replace(". ", " ").upper() for x in old])
    page.goto(f"/import/{third}")
    page.wait_for_load_state("networkidle")
    known = page.locator("#import-same-known")
    known.locator("summary").click()
    assert known.locator("[data-possible]").count() == 3
    assert _violations(page) == []
    _shot(page, "duplicados-recordados")
    with page.expect_navigation():
        known.locator('[data-field="distinct_rows"]').first.click()
    assert known.locator("[data-possible]").count() == 2
    assert page.locator("#import-possible").get_by_text("Distintos, se importará").count() == 1
    watch.check()


def test_a_similar_category_is_suggested_and_can_be_created_anyway(
    admin: Any, server: Server, watch: Watch
) -> None:
    page = admin
    r = server.harness.call(
        "admin", "POST", "/categories", json_body={"name": "Mascotas exóticas", "kind": "expense"}
    )
    assert r.status_code == 201, r.text
    watch.expected.append("/categories")
    page.goto("/categories")
    page.wait_for_load_state("networkidle")
    form = page.locator('form[data-submit="category-create"]')
    form.evaluate(
        "(f) => { for (let n = f; n; n = n.parentElement) {"
        " if (n.tagName === 'DETAILS') { n.open = true; } n.hidden = false; } }"
    )
    page.fill("#nc-name", "Mascota exotica")
    page.select_option("#nc-kind", "expense")
    form.locator("button[type=submit]").click()
    page.get_by_text("Ya tienes «Mascotas exóticas»").wait_for()
    _shot(page, "categoria")
    with page.expect_navigation():
        form.locator("button[type=submit]").click()
    assert page.get_by_text("Mascota exotica").count() >= 1
    watch.check()
