"""`tests/imports/profile_examples.py` is the YAML of IMPORT_PROFILES section 21, no other."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from app.imports.profile import ImportProfile
from tests.imports.profile_examples import EXAMPLES

DOC = Path(__file__).resolve().parents[2] / "docs" / "IMPORT_PROFILES.md"
_FENCE = "`" * 3


def doc_blocks() -> dict[str, str]:
    text = DOC.read_text(encoding="utf-8")
    start = text.index("## 21. Ejemplos")
    body = text[start:]
    blocks: dict[str, str] = {}
    pattern = rf"### (21\.\d) [^\n]*\n\n{_FENCE}yaml\n(.*?)\n{_FENCE}"
    for number, yaml_text in re.findall(pattern, body, flags=re.S):
        blocks[number] = yaml_text + "\n"
    return blocks


def test_every_example_of_the_document_is_in_the_tests_and_the_other_way_round() -> None:
    assert set(doc_blocks()) == set(EXAMPLES) == {f"21.{n}" for n in range(1, 7)}


def test_the_examples_are_the_documented_ones() -> None:
    for number, doc_text in doc_blocks().items():
        assert yaml.safe_load(EXAMPLES[number]) == yaml.safe_load(doc_text), number
        assert (
            ImportProfile.from_yaml(EXAMPLES[number]).sha256()
            == ImportProfile.from_yaml(doc_text).sha256()
        ), number
