"""The fees and expenses of a loan in the browser (SPEC 16.3.13). Everything is invented."""

from __future__ import annotations

import re
from typing import Any

import pytest

from tests.e2e.conftest import Server, Watch
from tests.e2e.test_advances import _look
from tests.e2e.test_loan_events import _get, _loan, _move, _open, _post, admin

__all__ = ["admin"]

pytestmark = [pytest.mark.slow, pytest.mark.e2e]


def _expenses(page: Any, loan: str) -> Any:
    page.goto("about:blank")
    page.goto(f"{loan}#tab-costs")
    page.wait_for_selector("#cost-add")
    return page.locator("#loan-costs tbody tr")


def _add(page: Any, kind: str, day: str, amount: str, paid: str | None = None) -> None:
    page.select_option("#cost-add-kind", label=kind)
    page.fill("#cost-add-date", day)
    page.fill("#cost-add-amount", amount)
    if paid is not None:
        page.select_option("#cost-add-withheld_from", paid)
    with page.expect_navigation():
        page.click('#cost-add button[type="submit"]')


def test_the_expenses_and_what_the_loan_costs(admin: Any, server: Server, watch: Watch) -> None:
    page = admin
    loan = _loan(server, "Prestamo inventado con gastos", principal="100000", n_payments=60)
    rows = _expenses(page, loan)
    _add(page, "Tasación", "2024-12-16", "300")
    _add(page, "Notaría", "2025-01-10", "600")
    _add(page, "Registro", "2025-01-20", "210,50")
    assert rows.count() == 3
    assert rows.filter(has_text="Sin vincular").count() == 3
    _look(page, "costs-none")

    _move(server, "2024-12-16", "-300", "Cargo inventado de tasación")
    _move(server, "2025-01-10", "-600", "Cargo inventado A")
    _move(server, "2025-01-11", "-600", "Cargo inventado B")
    _move(server, "2025-01-22", "-260.50", "Cargo inventado de registro")
    _move(server, "2025-01-29", "40", "Abono inventado de registro")
    _expenses(page, loan)
    assert rows.filter(has_text="Propuesta").count() == 1
    assert rows.filter(has_text="Varios posibles").count() == 1
    _look(page, "costs-proposed")

    with page.expect_navigation():
        rows.filter(has_text="Tasación").locator("text=Aceptar").click()
    # a charge and what was given back of it: the difference is told, and it can be used
    with page.expect_navigation():
        rows.filter(has_text="Registro").locator("text=Elegir los cargos").click()
    form = page.locator("#event-link-form")
    form.locator("tr", has_text="Cargo inventado de registro").locator("input").check()
    form.locator("tr", has_text="Abono inventado de registro").locator("input").check()
    assert re.sub(r"\D", "", page.inner_text("[data-sum-marked]")) == "22050"
    _look(page, "costs-choosing")
    with page.expect_navigation(url=re.compile("#tab-costs$")):
        form.locator('button[type="submit"]').click()
    land = rows.filter(has_text="Registro")
    assert "No coincide con lo escrito" in land.inner_text()
    _look(page, "costs-linked")
    with page.expect_navigation():
        land.locator("text=Usar lo pagado").click()
    assert "No coincide con lo escrito" not in land.inner_text()
    assert "220,50" in land.locator("td").nth(2).inner_text()

    page.goto("about:blank")
    page.goto(loan)
    card = page.locator("#loan-cost")
    assert "1.120,50" in card.locator("tr", has_text="Comisiones y gastos").inner_text()
    assert "No es la TAE" in card.inner_text()
    _look(page, "cost-card")

    page.goto("/movements?search=inventado+de+tasaci%C3%B3n")
    badge = page.locator("a.badge-link", has_text="Gasto de préstamo")
    assert str(badge.get_attribute("href")).endswith(f"{loan}#tab-costs")


def test_a_fee_taken_out_of_the_money(admin: Any, server: Server, watch: Watch) -> None:
    page = admin
    loan = _loan(
        server, "Prestamo inventado con apertura", principal="100000", n_payments=60,
        opening_fee="1000",
    )  # fmt: skip
    _move(server, "2025-01-02", "98700", "Abono inventado sin descuentos")
    rows = _expenses(page, loan)
    assert rows.filter(has_text="Con un cargo aparte").count() == 1
    with page.expect_navigation():
        rows.locator("text=Editar").first.click()
    assert page.input_value("#cost-form-amount").startswith("1000")
    page.select_option("#cost-form-withheld_from", "0")
    with page.expect_navigation(url=re.compile("#tab-costs$")):
        page.click('#cost-form button[type="submit"]')
    assert rows.filter(has_text="Aún no cuenta").count() == 1
    _look(page, "costs-withheld-waiting")

    # the entry brings 300 less than the loan minus its fee: they are said, not counted
    events = _open(page, loan)
    with page.expect_navigation():
        events.locator("text=Elegir el abono").click()
    page.locator("#event-link-form tr", has_text="Abono inventado").locator("input").check()
    with page.expect_navigation(url=re.compile("#tab-events$")):
        page.click('#event-link-form button[type="submit"]')
    assert "de los que se descontaron" in events.inner_text()
    assert "300,00" in events.locator(".match-note", has_text="por explicar").inner_text()
    _look(page, "events-withheld")
    with page.expect_navigation():
        events.locator("text=Añadirlo como gasto descontado").click()
    assert page.input_value("#cost-form-withheld_from") == "0"
    page.select_option("#cost-form-kind", label="Impuestos")
    with page.expect_navigation(url=re.compile("#tab-costs$")):
        page.click('#cost-form button[type="submit"]')
    assert rows.filter(has_text="Cuenta con la disposición").count() == 2
    _look(page, "costs-withheld")
    _open(page, loan)
    assert "por explicar" not in events.inner_text()

    page.goto("/movements?search=inventado+sin+descuentos")
    assert "1.300,00" in page.locator("tr", has_text="Disposición de préstamo").inner_text()


def test_the_entry_that_came_without_the_opening_fee(
    admin: Any, server: Server, watch: Watch
) -> None:
    page = admin
    loan = _loan(server, "Prestamo inventado E", principal="100000", opening_fee="1000")
    _move(server, "2025-01-02", "99000", "Abono inventado E")
    rows = _open(page, loan)
    assert "Al aceptar, pasará a descontada" in rows.inner_text()
    _look(page, "events-opening-fee")
    with page.expect_navigation():
        rows.locator("button", has_text="Aceptar").click()
    assert "de los que se descontaron" in rows.inner_text()
    [cost] = _get(server, f"{loan}/costs.json")["costs"]
    assert cost["withheld_from"] == 0


def test_the_initial_disbursement_goes_away(admin: Any, server: Server, watch: Watch) -> None:
    """What happened with its expenses is told, and stays until it has been read."""
    page = admin
    loan = _loan(server, "Prestamo inventado F", principal="8000")
    body = {"kind": "taxes", "on_date": "2025-01-01", "amount": "50", "withheld_from": 0}
    _post(server, f"{loan}/costs", body)
    _open(page, loan)
    page.select_option("#event-kind", "disbursement")
    page.fill("#event-date", "2025-01-15")
    page.fill("#event-amount", "8000")
    page.click('#event-add button[type="submit"]')
    told = page.locator('[role="alert"]', has_text="han pasado a «con un cargo aparte»")
    told.wait_for(state="visible")
    _look(page, "costs-told")
    with page.expect_navigation(url=re.compile("#tab-costs$")):
        told.locator("button").click()
    assert "Con un cargo aparte" in page.locator("#loan-costs tbody tr").inner_text()
