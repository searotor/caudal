"""The import preview as the page reads it (SPEC 6.6.3) and the `resolve` match decisions.

The invented book and statement of 6.6.7 come from the importer tests."""

from __future__ import annotations

from collections.abc import Iterator
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from app.auth.modes import Mode
from tests.api.conftest import Harness, build_harness
from tests.imports.match_support import PROFILE, build_book, statement_csv
from tests.imports.service_support import add_profile

JSON = {"Accept": "application/json"}


@pytest.fixture
def h(tmp_path: Path) -> Iterator[Harness]:
    harness = build_harness(tmp_path / "data", Mode.STANDALONE)
    yield harness
    harness.services.engine.dispose()


def upload(h: Harness) -> tuple[dict[str, Any], dict[str, int]]:
    env: Any = SimpleNamespace(factory=h.services.factory)
    ids = build_book(env)
    profile = add_profile(env, PROFILE)
    r = h.call(
        "admin",
        "POST",
        "/import/upload",
        data={"profile_id": str(profile), "account_id": str(ids["C"])},
        files={"file": ("c.csv", statement_csv(), "text/csv")},
        headers=JSON,
    )
    assert r.status_code == 200, r.text
    return r.json(), ids


def check(preview: dict[str, Any], ids: dict[str, int]) -> None:
    proposals = {p["kind"] + ":" + str(p["action"]): p for p in preview["internal_matches"]}
    assert set(proposals) == {"transfer:None", "charge:link", "charge:ignore"}
    t = proposals["transfer:None"]
    assert t["key_text"].startswith("transfer:r") and t["key_text"].endswith(":m1")
    assert t["key"]["kind"] == "transfer" and isinstance(t["key"]["first"], dict)
    assert t["key"]["second"] == 1 and t["days"] == 1
    assert t["first"]["ref"] is not None and t["first"]["movement_id"] is None
    assert (
        Decimal(t["first"]["amount"]) == Decimal("-1000") and t["first"]["account_id"] == ids["C"]
    )
    assert t["first"]["trade_date"] == "2025-03-03" and t["first"]["description"]
    assert t["second"]["movement_id"] == 1 and t["second"]["account_id"] == ids["A"]
    assert t["decision"] is None
    link = proposals["charge:link"]
    assert link["key"]["first"] == 8 and isinstance(link["key"]["second"], dict)
    assert link["first"]["movement_id"] == 8 and link["second"]["ref"] is not None
    legs = {
        a["ref"] if isinstance(a["ref"], int) else a["ref"]["row"]: a
        for a in preview["ambiguous_matches"]
    }
    assert len(legs) == 2
    for leg in legs.values():
        assert len(leg["candidates"]) == 2
        assert all(c["first"] and c["second"] for c in leg["candidates"])
    assert preview["match_truncated"] is False and preview["match_decisions"] == {}


def test_preview_exposes_proposals_with_their_sides(h: Harness) -> None:
    preview, ids = upload(h)
    check(preview, ids)
    again = h.call("admin", "GET", f"/import/{preview['batch_id']}", headers=JSON).json()
    check(again["preview"], ids)


def test_resolve_decisions_come_back_as_text_keys(h: Harness) -> None:
    preview, _ids = upload(h)
    batch = preview["batch_id"]
    key = next(p["key_text"] for p in preview["internal_matches"] if p["kind"] == "transfer")
    r = h.call(
        "admin", "POST", f"/import/{batch}/resolve", json_body={"accept_match": [key]}, headers=JSON
    )
    assert r.status_code == 200, r.text
    after = r.json()
    assert after["match_decisions"] == {key: "accept"}
    decided = {p["key_text"]: p for p in after["internal_matches"]}
    assert decided[key]["decision"] == "accept" and decided[key]["first"] and decided[key]["second"]
    assert decided[key]["days"] == 1
    assert sum(1 for p in after["internal_matches"] if p["decision"] is None) == 2
    r = h.call(
        "admin", "POST", f"/import/{batch}/resolve", json_body={"revoke_match": [key]}, headers=JSON
    )
    assert r.json()["match_decisions"] == {}
    r = h.call(
        "admin",
        "POST",
        f"/import/{batch}/resolve",
        json_body={"accept_all_matches": True},
        headers=JSON,
    )
    assert sorted(r.json()["match_decisions"].values()) == ["accept"] * 3
    assert h.call("viewer", "GET", f"/import/{batch}", headers=JSON).status_code == 403
