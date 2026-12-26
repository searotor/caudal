"""The main interactive flows, driven through the real interface in Spanish (invented data)."""

from __future__ import annotations

import re
from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch, sign_in, wait_js

JSON = {"Accept": "application/json"}
pytestmark = [pytest.mark.slow, pytest.mark.e2e]


@pytest.fixture
def admin(page: Any, server: Server, watch: Watch) -> Any:
    server.set_locale("es")
    sign_in(page, server)
    return page


def _movements_total(page: Any) -> int:
    text = page.locator("#movements-results > p.muted").first.inner_text()
    return int(re.sub(r"\D", "", text.split()[0].replace(".", "")))


def test_movements_filter_fragment_and_manual_add(admin: Any, watch: Watch) -> None:
    page = admin
    page.goto("/movements")
    page.wait_for_load_state("networkidle")
    total = _movements_total(page)
    assert total > 5
    requests: list[str] = []
    page.on("request", lambda r: requests.append(r.url) if "/movements?" in r.url else None)
    page.select_option("select[name=type]", "contribution")
    with page.expect_response(lambda r: "/movements?" in r.url and "type=contribution" in r.url):
        page.click("form.filters button[type=submit]")
    wait_js(
        page,
        "(n) => document.querySelector('#movements-results > p').textContent.indexOf(n) === -1",
        str(total),
    )
    filtered = _movements_total(page)
    assert 0 < filtered < total
    assert "type=contribution" in page.url  # hx-push-url
    assert page.locator("#movements-results tbody tr").count() >= 1
    # the fragment is only the results, not a second copy of the page
    assert page.locator("#movements-results").count() == 1
    assert page.locator("form.filters").count() == 1

    # manual add
    page.goto("/movements")
    page.click('[data-reveal-toggle][aria-controls="movement-panel"]')
    page.select_option("#mv-account", index=1)
    page.select_option("#mv-type", "contribution")
    page.fill("#mv-date", "2026-01-10")
    page.fill("#mv-amount-entry", "123.45")
    page.fill("#mv-description", "E2E manual contribution")
    with page.expect_navigation():
        page.click("#movement-form button[type=submit]")
    page.wait_for_load_state("networkidle")
    assert _movements_total(page) == total + 1
    page.select_option("select[name=type]", "contribution")
    page.fill("#f-date_from, input[name=date_from]", "2026-01-10")
    page.fill("input[name=date_to]", "2026-01-10")
    page.click("form.filters button[type=submit]")
    page.wait_for_selector("text=E2E manual contribution")
    # edit it in place and delete it
    page.click("tr:has-text('E2E manual contribution') [data-edit-movement]")
    assert page.input_value("#mv-description") == "E2E manual contribution"
    assert page.input_value("#mv-amount-entry").startswith("123,45")  # Spanish household
    page.fill("#mv-description", "E2E edited contribution")
    with page.expect_navigation():
        page.click("#movement-form button[type=submit]")
    page.wait_for_load_state("networkidle")
    watch.check()


def test_import_upload_preview_override_confirm(admin: Any, server: Server, watch: Watch) -> None:
    page = admin
    raw = (server.demo_dir / "banco_cuenta_corriente.csv").read_bytes().decode("iso-8859-1")
    lines = []
    for line in raw.splitlines():
        cols = line.split(";")
        if len(cols) >= 9 and re.fullmatch(r"\d\d\.\d\d\.\d{4}", cols[0]):
            cols[2] = "E" + cols[2]
        lines.append(";".join(cols))
    payload = "\n".join(lines).encode("iso-8859-1")
    page.goto("/import")
    page.wait_for_load_state("networkidle")
    page.set_input_files(
        "#import-file", files=[{"name": "fresh.csv", "mimeType": "text/csv", "buffer": payload}]
    )
    option = page.locator("#import-profile option", has_text="orriente").first
    page.select_option("#import-profile", option.get_attribute("value"))
    page.click("#import-submit")
    page.wait_for_url(re.compile(r"/import/\d+\?rows_offset=0"))
    page.wait_for_load_state("networkidle")
    assert page.locator("#import-counts").count() == 1
    override = page.locator(".category-override").first
    choices = override.locator("option")
    assert choices.count() > 2
    override.select_option(index=2)
    with page.expect_navigation():
        page.click("[data-action=apply-decisions]")
    page.wait_for_load_state("networkidle")
    assert "A mano" in page.inner_text("#import-categories")
    ack = page.locator("#ack-dedupe")
    if ack.count():
        ack.check()
    with page.expect_navigation():
        page.click("[data-action=confirm]")
    page.wait_for_selector("#import-result")
    assert page.locator("#import-result .badge").count() >= 1
    watch.check()


def test_reconciliation_adjust(admin: Any, server: Server, watch: Watch) -> None:
    page = admin
    h = server.harness
    sid = server.ids["snapshot"]
    report = h.call("admin", "GET", f"/reconciliation/{sid}", headers=JSON).json()["report"]
    if report["ok"]:  # make the ledger differ from the declared position
        created = h.call(
            "admin",
            "POST",
            "/movements",
            json_body={
                "account_id": report["account_id"],
                "type": "contribution",
                "trade_date": report["as_of"],
                "amount": "7.00",
                "currency": "EUR",
                "description": "E2E drift",
            },
        )
        assert created.status_code == 201, created.text
    target = sid
    page.goto(f"/reconciliation/{target}")
    page.wait_for_load_state("networkidle")
    with page.expect_navigation():
        page.click("[data-action=recon-adjust]")
    page.wait_for_load_state("networkidle")
    assert page.locator("#recon-summary .badge", has_text="Coincide").count() == 1
    watch.check()


def test_rule_create_and_bulk_apply_with_polling(admin: Any, watch: Watch) -> None:
    page = admin
    page.goto("/categories/rules")
    page.wait_for_load_state("networkidle")
    page.click('[data-reveal-toggle][aria-controls="rule-panel"]')
    page.fill("#rule-value", "nomina")
    wait_js(page, "() => document.querySelectorAll('#rule-category option').length > 1")
    page.select_option("#rule-category", index=1)
    page.click("[data-action=rule-test]")
    wait_js(page, "() => document.getElementById('rule-test-result').textContent.length > 0")
    # the rule is only tested, not saved: the result says so (the block application ignores it)
    assert "aún no está guardada" in page.inner_text("#rule-test-result")
    with page.expect_navigation():
        page.click("#rule-form button[type=submit]")
    page.wait_for_load_state("networkidle")
    assert page.locator("#rules-list code", has_text="nomina").count() >= 1
    page.uncheck("#bulk-only")
    page.click("#bulk-preview-btn")
    page.wait_for_selector("#bulk-preview:not([hidden])")
    summary = page.inner_text("#bulk-summary")
    assert re.search(r"\d+ de \d+ movimientos", summary), summary
    if page.locator("#bulk-confirm-btn").is_enabled():
        page.click("#bulk-confirm-btn")
        wait_js(
            page,
            "() => document.getElementById('bulk-status').textContent.indexOf('Hecho') === 0",
            timeout=30,
        )
    # edit, deactivate, delete through the keyboard-friendly buttons
    page.click("[data-action=rule-toggle] >> nth=0")
    page.wait_for_load_state("networkidle")
    page.click("[data-action=rule-delete] >> nth=0")
    page.click("[data-action=rule-delete] >> nth=0")
    page.wait_for_load_state("networkidle")
    watch.check()


def test_projection_controls_and_charts(admin: Any, watch: Watch) -> None:
    page = admin
    page.goto("/cashflow/projection")
    page.wait_for_load_state("networkidle")
    page.fill("#pj-return", "5")
    page.select_option("#pj-window", "12")
    page.fill("#pj-months", "24")
    with page.expect_navigation():
        page.click("form[aria-label='Controles de la proyección'] button[type=submit]")
    page.wait_for_load_state("networkidle")
    assert "r=5" in page.url
    assert "months=24" in page.url
    assert page.input_value("#pj-months") == "24"
    for canvas_id in ("bridge-chart", "projection-chart"):
        drawn = page.evaluate(
            """(id) => { const c = document.getElementById(id);
              const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
              for (let i = 3; i < d.length; i += 4) { if (d[i]) return true; } return false; }""",
            canvas_id,
        )
        assert drawn, canvas_id
    watch.check()


def test_logout(admin: Any, watch: Watch) -> None:
    page = admin
    page.goto("/")
    page.click("text=Cerrar sesión")
    page.wait_for_url(re.compile(r"/login"))
    page.goto("/movements")
    page.wait_for_url(re.compile(r"/login"))
    watch.expected.append("/movements")
    watch.check()


def test_password_change_checks_the_repeated_field(
    context: Any, page: Any, server: Server, watch: Watch
) -> None:
    from tests.api.conftest import PASSWORD

    server.set_locale("en")
    page.goto("/login")
    page.fill("input[name=username]", "bob")
    page.fill("input[name=password]", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_url(lambda url: not url.endswith("/login"))
    page.goto("/me/password")
    new = "another long passphrase 2026 xq"
    page.fill("input[name=current]", PASSWORD)
    page.fill("#f-new", new)
    page.fill("#f-repeat", new + "x")
    assert not page.evaluate("document.getElementById('f-repeat').checkValidity()")
    assert page.evaluate("document.getElementById('f-repeat').validationMessage")
    page.click("#password-form button[type=submit]")
    assert "/me/password" in page.url  # blocked by the browser validation, nothing was sent
    page.fill("#f-repeat", new)
    assert page.evaluate("document.getElementById('f-repeat').checkValidity()")
    assert page.locator(".strength p").inner_text() not in ("", None)
    with page.expect_navigation():
        page.click("#password-form button[type=submit]")
    assert (
        page.url.rstrip("/").endswith(str(server.url).rstrip("/")) or "/me/password" not in page.url
    )
    watch.check()


def test_rule_form_opens_prefilled_from_a_movement(
    admin: Any, server: Server, watch: Watch
) -> None:
    page = admin
    h = server.harness
    rows = h.call("admin", "GET", "/movements?type=withdrawal", headers=JSON).json()["items"]
    movement = next(r for r in rows if r["description"])
    page.goto(f"/categories/rules?from_movement={movement['id']}")
    page.wait_for_load_state("networkidle")
    assert page.input_value("#rule-value") != ""
    assert page.input_value("#rule-sign") == "negative"
    wait_js(page, "() => document.querySelectorAll('#rule-account option').length > 1")
    assert page.input_value("#rule-account") == str(movement["account_id"])
    watch.check()


def test_navigate_refuses_anything_but_same_origin_paths(admin: Any, watch: Watch) -> None:
    page = admin
    page.goto("/")
    start = page.url
    for bad in (
        "/\\evil.example",
        "//evil.example",
        "/a\\b",
        "/a\nb",
        "/a\u0000b",
        "https://evil.example",
    ):
        page.evaluate("(p) => window.caudal.navigate(p)", bad)
    page.wait_for_timeout(500)
    assert page.url == start
    watch.check()


def test_failed_logins_notice_shows_once_and_promotions_can_be_dismissed(
    page: Any, server: Server, watch: Watch
) -> None:
    from app.core.types import Actor, Role
    from tests.api.conftest import PASSWORD

    server.set_locale("es")
    services = server.harness.services
    assert services.users is not None
    carol = next(
        u.id
        for u in services.users.list_users(Actor("user", "1", Role.ADMIN))
        if u.username == "carol"
    )
    services.users.set_role(Actor("user", "1", Role.ADMIN), carol, Role.ADMIN)
    page.goto("/login")
    page.fill("input[name=username]", "carol")
    page.fill("input[name=password]", "wrong password entirely 1")
    watch.expected.append("/login")
    page.click("button[type=submit]")
    page.wait_for_selector(".form-error:not([hidden])")
    page.wait_for_timeout(2500)  # the login throttle asks for a short pause after a failure
    page.fill("input[name=password]", PASSWORD)
    page.click("button[type=submit]")
    page.wait_for_url(lambda url: not url.endswith("/login"))
    page.wait_for_load_state("networkidle")  # the landing page is the first page after login
    assert page.locator("#failed-logins-notice").count() == 1
    assert page.locator("#promotion-notices").count() == 1
    with page.expect_navigation():
        page.click("#promotion-notices button[type=submit]")
    page.wait_for_load_state("networkidle")
    assert page.locator("#failed-logins-notice").count() == 0  # shown only once
    assert page.locator("#promotion-notices").count() == 0
    watch.check()


def test_a_web_page_xls_offers_to_adapt_the_profile(
    admin: Any, server: Server, watch: Watch
) -> None:
    """A profile of another file type (here CSV) and an .xls that is a web page: the import
    screen offers «Adapt the profile to this file» instead of only the error (0.1.0.dev9)."""
    page = admin
    rows = "".join(
        f"<tr><td>0{d}.03.2025</td><td>Invented shop {d}</td><td>-1{d},00</td></tr>"
        for d in range(1, 6)
    )
    html = (
        '<html><head><meta charset="iso-8859-1"></head><body><table>'
        "<tr><th>Fecha</th><th>Concepto</th><th>Importe</th></tr>" + rows + "</table></body></html>"
    ).encode("iso-8859-1")
    page.goto("/import")
    page.wait_for_load_state("networkidle")
    assert "?v=" in (
        page.locator("script[src*='/static/js/imports.js']").get_attribute("src") or ""
    )
    page.set_input_files(
        "#import-file",
        files=[{"name": "statement.xls", "mimeType": "application/vnd.ms-excel", "buffer": html}],
    )
    option = page.locator("#import-profile option", has_text="orriente").first
    page.select_option("#import-profile", option.get_attribute("value"))
    page.click("#import-submit")
    page.wait_for_selector("#import-adapt:not([hidden])")
    assert page.locator("#import-adapt-button").is_visible()
    watch.problems = [p for p in watch.problems if "415" not in p]  # the expected answer
    watch.check()


def test_toasts_are_opaque_and_keep_the_details_apart(admin: Any, watch: Watch) -> None:
    page = admin
    page.goto("/import")
    page.wait_for_load_state("networkidle")
    page.evaluate(
        "const C = window.CaudalUI;C.fail(new C.ApiFailure(415, 'E_FILE_PROFILE_TYPE', '0123abcd'))"
    )
    toast = page.locator("#messages .message-error")
    toast.wait_for()
    background = toast.evaluate("el => getComputedStyle(el).backgroundColor")
    assert background not in ("rgba(0, 0, 0, 0)", "transparent")
    assert "E_FILE_PROFILE_TYPE" in toast.locator(".message-details").inner_text()
    assert "E_FILE_PROFILE_TYPE" not in toast.locator("p").first.inner_text()
    toast.locator(".message-close").click()
    assert page.locator("#messages .message").count() == 0
    watch.check()


def test_a_trial_without_account_and_rules_from_the_trial(admin: Any, watch: Watch) -> None:
    """The verification screen runs a trial with no account, shows translated counts and types,
    and adds a rule for a type text without one; the trial then runs again (0.1.0.dev10)."""
    page = admin
    head = (
        "Fecha de operación;Fecha valor;Referencia;Operación;ISIN;Fondo;Concepto;"
        "Participaciones;Valor liquidativo;Importe;Divisa\n"
    )
    rows = (
        "03/03/2025;03/03/2025;QZ-1;SUSCRIPCION;QZ0000000009;Qz Alpha Fund;Alta;10;5,00;50,00;EUR\n"
        "04/03/2025;04/03/2025;QZ-2;COMPRA ESPECIAL;QZ0000000009;Qz Alpha Fund;Alta;2;5,00;"
        "10,00;EUR\n"
        "Total;;;;;;;;;60,00;\n"
    )
    page.goto("/profiles")
    page.wait_for_load_state("networkidle")
    row = page.locator("#profile-list tr", has_text="operaciones de fondos (CSV)").first
    href = row.locator("a[href*='/profiles/']").first.get_attribute("href") or ""
    pid = re.search(r"/profiles/(\d+)", href).group(1)  # type: ignore[union-attr]
    page.goto(f"/profiles/{pid}/verify")
    page.wait_for_load_state("networkidle")
    page.set_input_files(
        "#trial-file",
        files=[{"name": "ops.csv", "mimeType": "text/csv", "buffer": (head + rows).encode()}],
    )
    page.click("#trial-submit")  # no account chosen
    page.wait_for_selector("#trial-result:not([hidden])")
    counts = page.locator("#trial-counts").inner_text()
    assert "Filas leídas bien" in counts
    assert "Filas con errores" in counts
    assert "Compra" in page.locator("#trial-types").inner_text()  # SUSCRIPCION → Compra
    assert "W_TRIAL_NO_ACCOUNT" in page.locator("#trial-issues").inner_text()
    assert page.locator("#mark-verified").is_disabled()
    page.select_option("#trial-unknown select", "buy")
    page.click("#trial-add-rules")
    wait_js(page, "() => document.querySelectorAll('#trial-unknown li').length === 0")
    assert page.locator("#mark-verified").is_enabled()
    watch.check()


def test_the_portfolio_by_account_and_its_filter(admin: Any, watch: Watch) -> None:
    page = admin
    page.goto("/instruments")
    page.wait_for_load_state("networkidle")
    assert page.locator(".portfolio-group").count() >= 1
    page.click("#price-filter a:has-text('Sin fuente')")
    page.wait_for_url(re.compile(r"price=none"))
    page.click("nav.tabs a:has-text('Lista única')")
    page.wait_for_url(re.compile(r"view=list"))
    assert "price=none" in page.url
    assert page.locator(".portfolio-group").count() == 0
    watch.check()
