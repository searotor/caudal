"""The figures of two invented households are, character by character, the ones 1.0.2 gave.

A difference is a change of a calculation. Only a change that was declared beforehand updates the
files, with `scripts/update_figures.py`, and the reason goes in its commit.
"""

from __future__ import annotations

import json
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from tests.golden import figures, households

HERE = Path(__file__).resolve().parent
SHOWN = 20


def _differences(old: Any, new: Any, path: str = "") -> Iterator[str]:
    if isinstance(old, dict) and isinstance(new, dict):
        for key in sorted(old.keys() | new.keys()):
            yield from _differences(old.get(key), new.get(key), f"{path}/{key}")
    elif isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        for n, (a, b) in enumerate(zip(old, new, strict=True)):
            yield from _differences(a, b, f"{path}/{n}")
    elif old != new:
        yield f"{path}: {str(old)[:60]} -> {str(new)[:60]}"


def _check(name: str, found: str) -> None:
    stored = (HERE / name).read_text("utf-8")
    if found != stored:
        changed = list(_differences(json.loads(stored), json.loads(found)))
        pytest.fail(f"{len(changed)} figures changed\n" + "\n".join(changed[:SHOWN]))


def test_figures_of_the_small_household(tmp_path: Path) -> None:
    document, today = households.small_document(tmp_path / "demo")
    households.write_database(document, tmp_path / "small.db", today)
    found = figures.snapshot(tmp_path / "small.db", tmp_path / "data", today, whole=True)
    _check("small.json", found)


@pytest.mark.slow
def test_figures_of_the_large_household(tmp_path: Path) -> None:
    document, today = households.large_document()
    households.write_database(document, tmp_path / "large.db", today)
    found = figures.snapshot(tmp_path / "large.db", tmp_path / "data", today, whole=False)
    _check("large.json", found)


def test_the_large_household_has_what_it_promises() -> None:
    document, _today = households.large_document()
    again, _today = households.large_document()
    assert document == again
    assert 39_000 <= len(document["movements"]) <= 41_000
    assert len(document["accounts"]) == 12
    assert {a["currency"] for a in document["accounts"]} == {"EUR", "USD"}
    assert len(document["instruments"]) == 30
    assert len(document["holders"]) == 2
    assert len(document["loans"]) == 1
    assert len(document["assets"]) == 2
    assert len(document["deposits"]) == 10
    assert Counter(len(g["many"]) > 1 for g in document["groups"]) == {True: 20}
    assert all(i["isin"].startswith("QZ") for i in document["instruments"])
