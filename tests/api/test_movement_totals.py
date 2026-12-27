"""Total of what is filtered (SPEC 16.2.3): the whole filter, by currency, with the transfers and
what counts told apart. Invented data."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest

from tests.golden import figures, households

from .conftest import Harness
from .test_category_suggestions import _created, post

D = Decimal
JSON = {"Accept": "application/json"}


def _get(h: Harness, path: str, who: str = "viewer") -> dict[str, Any]:
    r = h.call(who, "GET", path, headers=JSON)
    assert r.status_code == 200, r.text
    return dict(r.json())


def _account(h: Harness, name: str, currency: str = "EUR") -> int:
    return _created(h, "/accounts", {
        "institution_id": 1, "name": name, "type": "current", "currency": currency,
    })  # fmt: skip


def _move(h: Harness, account: int, amount: str, currency: str = "EUR", **kw: Any) -> int:
    kind = "withdrawal" if amount.startswith("-") else "contribution"
    return _created(h, "/movements", {
        "account_id": account, "type": kind, "trade_date": "2025-03-04", "amount": amount,
        "currency": currency, "description": "Inventado", **kw,
    })  # fmt: skip


def _plain(total: dict[str, Any]) -> tuple[str, Decimal, Decimal, Decimal]:
    return total["currency"], D(total["income"]), D(total["outflow"]), D(total["net"])


def test_the_example_by_hand(harness: Harness) -> None:
    """-40.00, -25.50 and +10.00 EUR (a refund) and -8.00 USD.
    EUR: in 10.00, out -65.50, net -55.50. USD: in 0, out -8.00, net -8.00."""
    h = harness
    _created(h, "/institutions", {"name": "Banco Inventado"})
    euros, dollars = _account(h, "Euros"), _account(h, "Dólares", "USD")
    for amount in ("-40.00", "-25.50", "10.00"):
        _move(h, euros, amount)
    _move(h, dollars, "-8.00", "USD")
    data = _get(h, "/movements")
    assert [_plain(t) for t in data["totals"]] == [
        ("EUR", D("10.00"), D("-65.50"), D("-55.50")),
        ("USD", D("0"), D("-8.00"), D("-8.00")),
    ]
    assert data["totals"][0]["transfers"]["count"] == 0
    assert "counted" not in data["totals"][0]  # not a list that comes from a figure
    assert data["pending"] == 4  # whatever the filter
    assert _get(h, "/movements?search=nada")["totals"] == []
    assert _get(h, "/movements?search=nada")["pending"] == 4
    assert _get(h, "/movements?page=9")["totals"] == data["totals"]


def test_the_amount_from_and_to(harness: Harness) -> None:
    h = harness
    _created(h, "/institutions", {"name": "Banco Inventado"})
    account = _account(h, "Euros")
    for amount in ("-49.99", "-50.00", "75.10", "-100.00", "100.01", "-1234.56"):
        _move(h, account, amount)

    def found(query: str) -> set[Decimal]:
        return {D(i["amount"]) for i in _get(h, f"/movements?{query}")["items"]}

    both = {D("-50"), D("75.1"), D("-100")}
    assert found("amount_min=50&amount_max=100") == both
    assert found("amount_min=50,00&amount_max=100.00") == both
    assert found("amount_min=100") == {D("-100"), D("100.01"), D("-1234.56")}
    assert found("amount_max=49.99&amount_min=") == {D("-49.99")}
    assert found("amount_min=1.234,56") == {D("-1234.56")}
    assert found("amount_min=50&amount_max=100&type=contribution") == {D("75.1")}
    assert found("amount_min=100&amount_max=50") == set()
    [total] = _get(h, "/movements?amount_min=50&amount_max=100")["totals"]
    assert _plain(total) == ("EUR", D("75.10"), D("-150.00"), D("-74.90"))
    export = h.call("viewer", "GET", "/movements/export?format=csv&amount_min=50&amount_max=100")
    assert export.status_code == 200
    assert len(export.text.strip().splitlines()) == 4
    page = h.call("viewer", "GET", "/movements?amount_min=50", headers={"Accept": "text/html"})
    assert 'name="amount_min"' in page.text and "amount_min=50&amp;format=csv" in page.text
    for bad in ("abc", "1e5", "NaN", "9" * 40):
        r = h.call("viewer", "GET", f"/movements?amount_min={bad}", headers=JSON)
        assert r.status_code == 400, bad


def test_the_transfers_are_in_the_total_and_apart(harness: Harness) -> None:
    h = harness
    _created(h, "/institutions", {"name": "Banco Inventado"})
    one, two = _account(h, "Una"), _account(h, "Otra")
    first, second = _move(h, one, "-100.00"), _move(h, two, "100.00")
    _move(h, one, "-3.00")
    r = post(h, "admin", "/transfers/pair", {"first_id": first, "second_id": second})
    assert r.status_code == 200, r.text
    [total] = _get(h, "/movements")["totals"]
    assert _plain(total) == ("EUR", D("100.00"), D("-103.00"), D("-3.00"))
    moved = total["transfers"]
    assert (moved["count"], D(moved["income"]), D(moved["outflow"])) == (2, D(100), D(-100))
    [total] = _get(h, f"/movements?account_id={one}")["totals"]
    moved = total["transfers"]
    assert (moved["count"], D(moved["income"]), D(moved["outflow"])) == (1, D(0), D(-100))

    # what the user files under «between your accounts» is a transfer too
    tree = _get(h, "/categories")["categories"]
    inner = next(c["id"] for c in tree if c["system_key"] == "internal.own_assets")
    third = _move(h, one, "-7.00")
    r = post(h, "admin", "/movements/category", {"ids": [third], "category_id": inner})
    assert r.status_code == 200, r.text
    [total] = _get(h, f"/movements?category_id={inner}")["totals"]
    assert (total["transfers"]["count"], D(total["transfers"]["outflow"])) == (1, D(-7))


# --------------------------------------------------------------------------- criterion 2.d


@pytest.fixture(scope="module")
def household(tmp_path_factory: pytest.TempPathFactory) -> Iterator[figures.Application]:
    """The invented household of the snapshot, with loans, deposits, transfers and funds."""
    root = tmp_path_factory.mktemp("totals")
    document, today = households.small_document(root / "demo")
    households.write_database(document, root / "small.db", today)
    with figures.application(root / "small.db", root / "data", today) as found:
        yield found


def _filters(app: figures.Application) -> list[str]:
    data = app.get("/reports/breakdown.json?period=year&ref=2024", "application/json").json()
    links = [data[side]["href"] for side in ("income", "expense")]
    links += [row["href"] for row in data["expense"]["rows"][:3]]
    parties = app.get(
        "/reports/counterparties.json?period=year&ref=2024", "application/json"
    ).json()
    text = str(parties)
    links += [text[at : text.index("'", at)] for at in [text.index("/movements?")]]
    loan = app.get("/categories", "application/json").json()["categories"]
    interest = next(c["id"] for c in loan if c["system_key"] == "expense.loan_interest")
    return [
        "/movements",
        "/movements?type=transfer_out",
        "/movements?type=buy&date_from=2024-01-01",
        "/movements?search=nomina",
        "/movements?amount_min=50&amount_max=100",
        "/movements?uncategorized=1",
        f"/movements?category_id={interest}",
        "/movements?holder=1&from=2024-01-01&to=2024-06-30",
        "/movements?account=1&account=2&counted=1",
        *links,
    ]


def test_the_total_is_the_sum_of_every_page(household: figures.Application) -> None:
    seen = 0
    for url in _filters(household):
        sums: dict[str, list[Decimal]] = {}
        page, items, totals = 0, 0, None
        while True:
            page += 1
            mark = "&" if "?" in url else "?"
            answer = household.get(f"{url}{mark}page={page}", "application/json")
            assert answer.status_code == 200, url
            data = answer.json()
            assert totals in (None, data["totals"]), url
            totals = data["totals"]
            for item in data["items"]:
                items += 1
                amount = D(item["amount"])
                row = sums.setdefault(item["currency"], [D(0)] * 4)
                row[0 if amount > 0 else 1] += amount
                row[2] += amount
                row[3] += D(item["counted_amount"])
            if page * data["page_size"] >= data["total"]:
                break
        assert items == data["total"], url
        assert {t["currency"]: [D(t[k]) for k in ("income", "outflow", "net")]
                for t in data["totals"]} == {k: v[:3] for k, v in sums.items()}, url  # fmt: skip
        for total in data["totals"]:
            if "counted" in total:
                seen += 1
                assert D(total["counted"]) == sums[total["currency"]][3], url
    assert seen >= 5
