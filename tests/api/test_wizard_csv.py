"""The profile wizard analysis detects or takes the CSV delimiter and encoding."""

from __future__ import annotations

from typing import Any

from tests.api.conftest import Harness

JSON = {"Accept": "application/json"}
FILE = (
    "Date;Concept;Amount;Balance\n"
    "01/03/2024;Café;-5,00;1.000,00\n"
    "02/03/2024;Salary invented;300,00;1.300,00\n"
).encode("cp1252")


def _analyze(h: Harness, data: bytes = FILE, **fields: str) -> Any:
    return h.call(
        "admin", "POST", "/profiles/new", data={"kind": "cash", **fields},
        files={"file": ("a.csv", data, "text/csv")}, headers=JSON,
    )  # fmt: skip


def test_the_delimiter_and_encoding_are_detected_and_returned(harness: Harness) -> None:
    r = _analyze(harness)
    assert r.status_code == 200, r.text
    proposal = r.json()["proposal"]
    assert (proposal["delimiter"], proposal["encoding"]) == (";", "cp1252")
    assert len(proposal["columns"]) == 4


def test_forced_values_are_used(harness: Harness) -> None:
    r = _analyze(harness, delimiter=",", encoding="iso-8859-1")
    assert r.status_code == 200, r.text
    proposal = r.json()["proposal"]
    assert (proposal["delimiter"], proposal["encoding"]) == (",", "iso-8859-1")
    assert len(proposal["columns"]) < 4  # read with the wrong delimiter on purpose
    ok = _analyze(harness, delimiter=";")
    assert len(ok.json()["proposal"]["columns"]) == 4


def test_invalid_parameters_are_rejected(harness: Harness) -> None:
    for fields in ({"delimiter": "x"}, {"encoding": "klingon"}, {"quote": "`"}):
        assert _analyze(harness, **fields).status_code == 400, fields
    assert _analyze(harness, encoding="utf-8").status_code == 400  # not utf-8: closed error
