"""No profile can carry code (THREAT_MODEL COM-D2): hostile YAML and hostile text."""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from app.community.validate import EntryRejected, validate_entry
from app.imports.match import profile_matches
from app.imports.readers import read_workbook
from app.imports.types import FileOptions, FileType, Limits, SheetSelector
from app.reports.export import ReportTable, export_table, protect
from tests.community.fake import NAME_A, REF_A
from tests.imports import catalog_fixtures as fx

BILLION = "a: &a [x,x,x,x,x,x,x,x]\n" + "".join(
    f"{chr(98 + i)}: &{chr(98 + i)} [{','.join(['*' + chr(97 + i)] * 8)}]\n" for i in range(9)
)


def named(value: str) -> str:
    return fx.PROFILE_A.replace(NAME_A, value)


def reject(profile: str | bytes, meta: str | bytes = fx.META) -> None:
    started = time.monotonic()
    with pytest.raises(EntryRejected):
        validate_entry(
            REF_A,
            profile.encode() if isinstance(profile, str) else profile,
            meta.encode() if isinstance(meta, str) else meta,
        )
    assert time.monotonic() - started < 5


def test_the_reference_entry_is_accepted() -> None:
    assert validate_entry(REF_A, fx.PROFILE_A.encode(), fx.META.encode()).entry.ref == REF_A


@pytest.mark.parametrize(
    "tag",
    [
        "!!python/object/apply:os.mkdir ['{path}']",
        "!!python/object/new:os.mkdir ['{path}']",
        "!!python/name:os.mkdir",
        "!!python/module:os",
        "!exec '{path}'",
        "!!binary aGVsbG8=",
        "!!str plain",
    ],
)
def test_tags_are_refused_and_nothing_runs(tag: str, tmp_path: Path) -> None:
    target = tmp_path / "ran"
    value = tag.format(path=target)
    reject(fx.PROFILE_A.replace(f"name: {NAME_A}", f"name: {value}"))
    reject(fx.PROFILE_A, fx.META.replace("Invented ledger download", value))
    assert not target.exists()


@pytest.mark.parametrize(
    "profile",
    [
        fx.PROFILE_A.replace(f"name: {NAME_A}", f"name: &n {NAME_A}"),
        fx.PROFILE_A + "description: *n\n",
        fx.PROFILE_A + "defaults: &d {a: 1}\nmore: {<<: *d}\n",
        BILLION,
        "a: " + "[" * 30_000 + "]" * 30_000,
        "a: " + "{a: " * 1_000 + "}" * 1_000,
        "".join(f"k{i}: {i}\n" for i in range(3_000)),
        fx.PROFILE_A + "description: " + "x" * 70_000 + "\n",
        fx.PROFILE_A + "---\nschema: 1\n",
        fx.PROFILE_A + "name: Twice\n",
        "%TAG ! tag:evil.example,2000:\n---\n" + fx.PROFILE_A,
        fx.PROFILE_A + "# __import__('os').system('id')\n",
        fx.PROFILE_A.replace("schema: 1", "schema: 2"),
        "just a string",
        "- a list",
        "",
    ],
    ids=lambda p: p[-40:],
)
def test_yaml_tricks_are_refused(profile: str) -> None:
    reject(profile)


@pytest.mark.parametrize(
    "extra",
    [
        'regex: ".*"',
        'pattern: "(a+)+$"',
        'url: "https://evil.example/x"',
        'path: "/etc/passwd"',
        'script: "alert(1)"',
        'formula: "=1+1"',
        "python: os.system",
        'include: "../other.yaml"',
    ],
)
def test_the_schema_has_no_place_for_code_paths_urls_or_regexes(extra: str) -> None:
    reject(fx.PROFILE_A + extra + "\n")
    reject(fx.PROFILE_A.replace("file: {type: csv", "file: {" + extra.strip() + ", type: csv"))
    reject(fx.PROFILE_A, fx.META + extra + "\n")


@pytest.mark.parametrize(
    "char",
    ["\x00", "\x07", "\x1b", "\x7f", "\x85", "\u202e", "\u2066", "\u200b", "\ufeff", "\u2028"],
    ids=lambda c: f"U+{ord(c):04X}",
)
def test_control_and_bidi_characters_are_refused(char: str) -> None:
    escape = f"\\u{ord(char):04x}"
    reject(named(f'"Invented{char}name"'))
    reject(named(f'"Invented{escape}name"'))  # written as an escape: only a character once parsed
    reject(fx.PROFILE_A, fx.META.replace("Invented Bank A", f'"Ban{escape}k"'))
    reject(fx.PROFILE_A, fx.META.replace("Invented ledger", f"Invented{char}ledger"))


def test_personal_data_a_weak_match_and_a_wrong_country_are_refused() -> None:
    iban = fx.make_iban("ES", "00000000000000000001")
    reject(fx.PROFILE_A + f'description: "Account {iban}"\n')
    reject(fx.PROFILE_A + 'description: "somebody@example.com"\n')
    reject(fx.PROFILE_A, fx.META.replace("Invented ledger download", f"Of {iban}"))
    reject(fx.PROFILE_A.replace('["Zorbland ref", "Quuxmove date", "Blargo amount"]', '["date"]'))
    reject(fx.PROFILE_A, fx.META.replace("country: es", "country: fr"))


def test_a_regex_like_string_is_only_ever_compared_literally() -> None:
    evil = "(a+)+$.*[^x]{9999}"
    profile = fx.PROFILE_A.replace("Zorbland ref", evil)
    item = validate_entry(REF_A, profile.encode(), fx.META.encode())
    options = FileOptions(delimiter=";", sheets=SheetSelector(index=0))

    def matches(header: str) -> bool:
        sample = fx.SAMPLE_A.replace("Zorbland ref", header).encode()
        return profile_matches(read_workbook(sample, FileType.CSV, options, Limits()), item.profile)

    started = time.monotonic()
    assert matches(evil)
    assert not matches("a" * 2_000 + "!")
    assert time.monotonic() - started < 1


def test_formula_looking_text_stays_inert_in_every_export() -> None:
    hostile = ['=HYPERLINK("https://evil.example","x")', "+1+1", "-2+3", "@SUM(A1)"]
    for value in hostile:
        meta = fx.META.replace("Invented Bank A", "'" + value.replace("'", "''") + "'")
        item = validate_entry(
            REF_A, named("'" + value + "'").encode(), meta.encode()
        )  # accepted: it is only text
        assert item.profile.name == value
        assert item.meta.institution == value
        assert protect(value) == "'" + value
        data, _media = export_table("x", ReportTable(["name"], [[item.profile.name]]), "csv")
        assert b"'" + value[:1].encode() in data
