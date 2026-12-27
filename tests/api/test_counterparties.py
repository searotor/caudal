"""Counterparties (SPEC 16.2.7): the screen, its changes, the report and the filter of ids."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from app.cashflow import counterparties
from app.cashflow.counterparties import movement_ids_for
from app.cashflow.keys import text_key
from app.core import similarity
from app.db import models as m
from tests.api.conftest import Harness
from tests.api.extra_book import book, get_json, harness_at_today
from tests.web.pagecheck import check_page

HTML = {"Accept": "text/html"}
YEAR = "period=last12&ref=2025-03"


@pytest.fixture
def harness(tmp_path: Path) -> Iterator[Harness]:
    h = harness_at_today(tmp_path / "data")
    yield h
    h.services.engine.dispose()


@pytest.fixture
def ids(harness: Harness) -> dict[str, int]:
    return book(harness)


def key(h: Harness, party: str) -> str:
    found = text_key(h.services.secret, party, None)
    assert found
    return found


def post(h: Harness, path: str, body: Any = None, who: str = "admin") -> Any:
    return h.call(who, "POST", path, json_body=body if body is not None else {})


def report(h: Harness, extra: str = "") -> Any:
    return get_json(h, f"/reports/counterparties.json?{YEAR}{extra}")


def rows(data: Any) -> dict[str, tuple[int, str]]:
    return {r["label"]: (r["count"], r["value"]) for r in data["rows"]}


def state(h: Harness) -> tuple[list[Any], ...]:
    with h.services.factory() as s:
        return (
            list(s.scalars(select(m.CounterpartyGroup.id))),
            list(s.scalars(select(m.CounterpartyGroupKey.text_key))),
            list(s.scalars(select(m.CounterpartyDismissal.key_a))),
        )


def test_the_report_joins_texts_and_can_go_back_to_the_exact_one(
    harness: Harness, ids: dict[str, int]
) -> None:
    exact = report(harness, "&exact=1")
    assert rows(exact)["SUPERMARKET TULIP 1000"] == (1, "100.00")
    joined = report(harness)
    found = rows(joined)
    # twelve references, one text once the numbers are gone, shown without the reference
    assert found["SUPERMARKET TULIP"] == (12, "1200.00")
    assert found["Supermarket Tulip online"] == (12, "1200.00")
    assert joined["total"] == exact["total"]
    by_label = {r["label"]: r for r in joined["rows"]}
    tulip = by_label["SUPERMARKET TULIP"]
    assert f"cpt={key(harness, 'SUPERMARKET TULIP')}" in tulip["href"]
    # a row that joins nothing is the same as with the exact text
    by_exact = {r["label"]: r for r in exact["rows"]}
    assert by_label["Fake Sofa"] == by_exact["Fake Sofa"]
    assert "Tulip" not in tulip["href"]


def test_merge_and_undo_leave_everything_as_it_was(harness: Harness, ids: dict[str, int]) -> None:
    before, exact = report(harness), report(harness, "&exact=1")
    a, b = key(harness, "SUPERMARKET TULIP"), key(harness, "Supermarket Tulip online")
    page = get_json(harness, "/counterparties")
    assert {page["proposals"][0]["first"]["key"], page["proposals"][0]["second"]["key"]} == {a, b}
    r = post(harness, "/counterparties/merge", {"keys": [a, b], "name": "Tulip"})
    assert r.status_code == 201, r.text
    group = r.json()["id"]
    assert rows(report(harness))["Tulip"] == (24, "2400.00")
    assert (
        f"cpg={group}" in next(x for x in report(harness)["rows"] if x["label"] == "Tulip")["href"]
    )
    assert report(harness, "&exact=1") == exact
    assert get_json(harness, "/counterparties")["proposals"] == []
    assert post(harness, f"/counterparties/{group}/rename", {"name": "Tulips"}).status_code == 200
    assert "Tulips" in rows(report(harness))
    assert post(harness, f"/counterparties/{group}/delete").status_code == 200
    assert report(harness) == before
    assert state(harness)[:2] == ([], [])
    assert get_json(harness, "/counterparties")["proposals"] == []  # not proposed again
    # joining them by hand again forgets that they were taken apart
    assert post(harness, "/counterparties/merge", {"keys": [a, b], "name": "T"}).status_code == 201
    assert state(harness)[2] == []


def test_split_merge_of_groups_and_dismiss(harness: Harness, ids: dict[str, int]) -> None:
    a, b = key(harness, "SUPERMARKET TULIP"), key(harness, "Supermarket Tulip online")
    c, d = key(harness, "Fake Sofa"), key(harness, "Roof Repairs Imaginary")
    first = post(harness, "/counterparties/merge", {"keys": [a, b], "name": "One"}).json()["id"]
    post(harness, "/counterparties/merge", {"keys": [c, d], "name": "Two"})
    # one text of each group brings both groups together, in the oldest
    r = post(harness, "/counterparties/merge", {"keys": [a, c], "name": "All"})
    assert r.json()["id"] == first
    groups, keys, _ = state(harness)
    assert groups == [first] and sorted(keys) == sorted([a, b, c, d])
    assert post(harness, f"/counterparties/{first}/split", {"keys": [c, d]}).status_code == 200
    assert sorted(state(harness)[1]) == sorted([a, b])
    assert post(harness, f"/counterparties/{first}/split", {"keys": [a]}).status_code == 200
    assert state(harness)[:2] == ([], [])

    e, f = key(harness, "Invented Employer"), key(harness, "Invented Bonus")
    assert post(harness, "/counterparties/proposals/dismiss", {"keys": [e, f]}).status_code == 200
    assert sorted([e, f])[0] in state(harness)[2]
    with harness.services.factory() as s:
        actions = set(s.scalars(select(m.AuditLog.action)))
        details = " ".join(str(x) for x in s.scalars(select(m.AuditLog.detail)))
    assert {"counterparty.merge", "counterparty.split", "counterparty.dismiss"} <= actions
    assert "Tulip" not in details and a not in details


def test_bad_requests_and_roles(harness: Harness, ids: dict[str, int]) -> None:
    a, b = key(harness, "SUPERMARKET TULIP"), key(harness, "Fake Sofa")
    good = {"keys": [a, b], "name": "Name"}
    group = post(harness, "/counterparties/merge", good).json()["id"]
    changes = [
        ("/counterparties/merge", good),
        (f"/counterparties/{group}/rename", {"name": "x"}),
        (f"/counterparties/{group}/split", {"keys": [a]}),
        (f"/counterparties/{group}/delete", {}),
        ("/counterparties/proposals/dismiss", {"keys": [a, b]}),
    ]
    before = state(harness)
    for path, body in changes:
        for who in ("viewer", "guest"):
            assert post(harness, path, body, who).status_code == 403, (path, who)
        r = harness.call("admin", "POST", path, json_body=body, csrf=False)
        assert r.status_code == 403, path
        assert post(harness, path, {**body, "extra": 1}).status_code == 400, path
    assert harness.call("guest", "GET", "/counterparties").status_code == 403
    for body in (
        {"keys": [a], "name": "x"},
        {"keys": [a, a], "name": "x"},
        {"keys": [a, "zz"], "name": "x"},
        {"keys": [a, "0" * 64], "name": "x"},
        {"keys": [a, b], "name": ""},
        {"keys": [a, b], "name": "a\u202eb"},
        {"keys": [a, b], "name": "x" * 121},
    ):
        assert post(harness, "/counterparties/merge", body).status_code == 400, body
    other = key(harness, "Invented Bonus")
    r = post(harness, f"/counterparties/{group}/split", {"keys": [other]})
    assert (r.status_code, r.json()["error"]) == (400, "E_COUNTERPARTY_UNKNOWN")
    r = post(harness, "/counterparties/999/delete")
    assert (r.status_code, r.json()["error"]) == (404, "E_COUNTERPARTY_GROUP_NOT_FOUND")
    for keys in ([a, a], [a, b], [a, "0" * 64]):  # [a, b] are already one group
        r = post(harness, "/counterparties/proposals/dismiss", {"keys": keys})
        assert r.status_code == 400, keys
    assert state(harness) == before
    for query in ("&exact=2", "&cpg=1"):
        assert (
            harness.call("admin", "GET", f"/reports/counterparties.json?{YEAR}{query}").status_code
            == 400
        )


def test_too_many_texts_say_so(
    harness: Harness, ids: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(similarity, "MAX_TEXTS", 2)
    page = get_json(harness, "/counterparties")
    assert page["limited"] is True and page["proposals"] == []


def test_a_group_has_a_limit(
    harness: Harness, ids: dict[str, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(counterparties, "MAX_GROUP_KEYS", 2)
    keys = [key(harness, p) for p in ("Fake Sofa", "Invented Bonus", "Invented Employer")]
    r = post(harness, "/counterparties/merge", {"keys": keys, "name": "x"})
    assert (r.status_code, r.json()["error"]) == (400, "E_COUNTERPARTY_TOO_MANY")


def test_movement_ids_for(harness: Harness, ids: dict[str, int]) -> None:
    secret = harness.services.secret
    a, b = key(harness, "SUPERMARKET TULIP"), key(harness, "Fake Sofa")
    group = post(harness, "/counterparties/merge", {"keys": [a, b], "name": "x"}).json()["id"]
    with harness.services.factory() as s:
        every = list(s.scalars(select(m.Movement.id).order_by(m.Movement.id.desc())))
        by_text = movement_ids_for(s, secret, text_key=a, group_id=None, ids=every)
        by_group = movement_ids_for(s, secret, text_key=None, group_id=group, ids=every)
        assert len(by_text) == 12 and by_text == [i for i in every if i in set(by_text)]
        assert set(by_group) == set(by_text) | {ids["said_no"]}
        assert movement_ids_for(s, secret, text_key=None, group_id=None, ids=every) == []
        assert movement_ids_for(s, secret, text_key=None, group_id=999, ids=every) == []
        assert movement_ids_for(s, secret, text_key=a, group_id=None, ids=[]) == []


def test_pages(harness: Harness, ids: dict[str, int]) -> None:
    a, b = key(harness, "SUPERMARKET TULIP"), key(harness, "Fake Sofa")
    post(harness, "/counterparties/merge", {"keys": [a, b], "name": "<b>Mine</b>"})
    page = harness.call("admin", "GET", "/counterparties", headers=HTML)
    check_page(page)
    assert "&lt;b&gt;Mine&lt;/b&gt;" in page.text and "<b>Mine</b>" not in page.text
    assert "/counterparties/merge" in page.text or "Nothing" in page.text
    assert "/split" in page.text and "/delete" in page.text
    reader = harness.call("viewer", "GET", "/counterparties", headers=HTML)
    check_page(reader)
    assert '<form method="post"' not in reader.text.split("<main")[1]
    ranking = harness.call("admin", "GET", f"/reports?tab=counterparties&{YEAR}", headers=HTML)
    check_page(ranking)
    assert "/counterparties" in ranking.text and "exact=1" in ranking.text
