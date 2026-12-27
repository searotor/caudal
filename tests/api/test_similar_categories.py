"""Suggest the category that exists, and choose where a withholding goes (1.0.2)."""

from __future__ import annotations

import pytest

from app.cashflow.similar_names import similar_names

from .conftest import Harness
from .test_category_edits import _code, _created, _seed
from .test_category_suggestions import post
from .test_interest_gaps import account, get, interest, move, taxed, text
from .test_interest_gaps import h as h  # the fixture of the interest tests


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Restaurante", "Restaurantes"),
        ("SUPERMERCADOS", "Supermercado"),
        ("Farmácia", "farmacia"),
        ("Tele-fonía", "Telefonia"),
        ("Impuestos", "Impuestos y tasas"),
        ("Taxes & fees", "Taxes"),
        ("Gasolina", "Gasolinna"),
        ("Seguro del coche", "Seguros coche"),
        ("Viajes", "Viaje"),
    ],
)
def test_almost_the_same_name(a: str, b: str) -> None:
    assert similar_names(a, b) and similar_names(b, a)


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("Coche 1", "Coche 2"),
        ("Casa", "Caza"),
        ("Luz", "Agua"),
        ("Viaje", "Viaje Italia"),
        ("Seguro coche", "Seguro hogar"),
        ("...", "Luz"),
        ("Ropa", "Ropa 2025"),
    ],
)
def test_other_names(a: str, b: str) -> None:
    assert not similar_names(a, b) and not similar_names(b, a)


def test_creating_one_almost_equal_asks_first(ingress: Harness) -> None:
    h = ingress
    pets = _created(h, "/categories", {"name": "Mascotas exóticas", "kind": "expense"})
    new = {"name": "Mascota exotica", "kind": "expense"}
    r = post(h, "admin", "/categories", new)
    assert _code(r) == (409, "E_CATEGORY_SIMILAR")
    assert r.json()["detail"] == {"category_id": pets}
    _created(h, "/categories", {**new, "allow_similar": True})
    # of another kind, or a name every category may have, it does not ask
    _created(h, "/categories", {"name": "Mascotas exótica", "kind": "income"})
    _created(h, "/categories", {"name": "Otras", "kind": "expense", "parent_id": pets})
    house = _seed(h, "expense.housing")
    _created(h, "/categories", {"name": "Otras", "kind": "expense", "parent_id": house})
    # a subcategory is found when creating a first-level one
    child = _created(h, "/categories", {"name": "Peluquería canina", "kind": "expense",
                                        "parent_id": pets})  # fmt: skip
    r = post(h, "admin", "/categories", {"name": "Peluquerías caninas", "kind": "expense"})
    assert r.json()["detail"] == {"category_id": child}
    # and its own category is not taken for it
    _created(h, "/categories", {"name": "Mascotas exóticas", "kind": "expense", "parent_id": pets})


def test_a_withholding_goes_to_the_chosen_subcategory(h: Harness) -> None:
    a = account(h)
    march = interest(h, a, "2026-03-01", "200")
    charge = move(h, a, "withdrawal", "2026-03-01", "-38", "income.interest")
    url = "/interest/list?year=2026"
    data = get(h, url)
    taxes, default = data["taxes_category_id"], data["taxes_default_id"]
    assert (taxes, default) == (_seed(h, "expense.taxes"), _seed(h, "expense.taxes.taxes"))
    r = post(h, "admin", f"/movements/{charge}/category", {"category_id": taxes})
    assert _code(r) == (400, "E_CATEGORY_NEEDS_CHILD")  # one of its subcategories (16.2.2)
    child = _created(h, "/categories", {"name": "Retenciones", "kind": "expense",
                                        "parent_id": taxes})  # fmt: skip
    page = text(h, url)
    assert "Impuestos y tasas › Retenciones" in page and "Poner el cargo en esta categoría" in page
    form = f'id="tax-gap-{charge}-category"'
    assert form in page
    assert f'<option value="{child}" selected>' not in page  # nothing used yet: he chooses
    r = post(h, "admin", f"/movements/{charge}/category", {"category_id": child})
    assert r.status_code == 200
    [entry] = [e for e in get(h, url)["entries"] if e["id"] == march]
    assert (entry["source"], entry["charge"]["category_id"]) == ("auto", child)
    # the next one comes with the category used last
    interest(h, a, "2026-05-01", "100")
    move(h, a, "withdrawal", "2026-05-01", "-19", "income.interest")
    assert f'<option value="{child}" selected>' in text(h, url)
    taxed(h, a, "2026-06-01", "-1")
