"""YAML loader (hostile input), canonical export, round trip and fuzzing of the profile loader."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
import yaml
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.imports.profile import MAX_YAML_BYTES, ImportProfile, load_profile_yaml
from app.imports.types import ProfileError
from tests.imports.profile_examples import EXAMPLES

DEMO_PROFILES = sorted((Path(__file__).parents[2] / "demo" / "profiles").glob("*.yaml"))
MINIMAL = """\
schema: 1
name: Minimal
kind: prices
file: {type: csv}
table: {header: {row: 1}}
columns: {date: Date, price: Price, isin: ISIN}
"""


def reject(text: str | bytes, code: str, path: str | None = None) -> None:
    with pytest.raises(ProfileError) as info:
        ImportProfile.from_yaml(text)
    assert info.value.code == code
    assert info.value.path == path


def nested(depth: int) -> str:
    """A mapping nested ``depth`` collections deep (the top-level mapping counts as 1)."""
    return "{a: " * (depth - 1) + "{a: 1}" + "}" * (depth - 1)


# --------------------------------------------------------------------------- hostile YAML


def test_minimal_loads() -> None:
    assert ImportProfile.from_yaml(MINIMAL).kind == "prices"
    assert ImportProfile.from_yaml(MINIMAL.encode()).kind == "prices"


def test_alias_bomb_is_rejected_cleanly() -> None:
    lines = ["a: &a [x, x, x, x, x, x, x, x, x]"]
    for name, prev in zip("bcdefghi", "abcdefgh", strict=True):
        refs = ", ".join([f"*{prev}"] * 9)
        lines.append(f"{name}: &{name} [{refs}]")
    reject("\n".join(lines), "E_PROFILE_YAML")


def test_alias_is_rejected() -> None:
    reject(MINIMAL + "x: &anchor 1\ny: *anchor\n", "E_PROFILE_YAML")


def test_anchor_without_alias_is_rejected() -> None:
    reject(MINIMAL.replace("name: Minimal", "name: &n Minimal"), "E_PROFILE_YAML")


def test_merge_key_is_rejected() -> None:
    reject(MINIMAL + "base: {a: 1}\nmore:\n  <<: {b: 2}\n", "E_PROFILE_YAML")


def test_duplicate_key_is_rejected() -> None:
    reject(MINIMAL + "name: Other\n", "E_PROFILE_YAML")
    reject(MINIMAL.replace("{date: Date,", "{date: Date, date: Other,"), "E_PROFILE_YAML")


@pytest.mark.parametrize(
    "tag",
    [
        "!!python/object/apply:os.system ['echo pwned']",
        "!!python/name:os.system",
        "!!python/object:builtins.object {}",
        "!!js/function 'x'",
        "!!str text",
        "!custom text",
        "!!binary aGVsbG8=",
    ],
)
def test_tags_are_rejected(tag: str) -> None:
    reject(MINIMAL.replace("name: Minimal", f"name: {tag}"), "E_PROFILE_YAML")


def test_python_tag_does_not_execute(tmp_path: Path) -> None:
    marker = tmp_path / "pwned"
    payload = (
        f"!!python/object/apply:pathlib.Path.touch [!!python/object/apply:pathlib.Path [{marker}]]"
    )
    reject(MINIMAL.replace("name: Minimal", f"name: {payload}"), "E_PROFILE_YAML")
    assert not marker.exists()


def test_depth_limit_is_10() -> None:
    assert load_profile_yaml(f"a: {nested(9)}")  # 10 collections deep: accepted by the loader
    reject(f"a: {nested(10)}", "E_PROFILE_YAML")  # 11 deep
    reject("[" * 5_000 + "]" * 5_000, "E_PROFILE_YAML")


def test_deeply_nested_valid_keys_still_fail_validation_not_crash() -> None:
    reject(MINIMAL + "x: " + nested(9) + "\n", "E_PROFILE_UNKNOWN_KEY", "x")


def test_scalar_count_limit() -> None:
    many = "\n".join(f"k{i}: {i}" for i in range(1_100))  # 2 200 scalars with the keys
    reject(many, "E_PROFILE_YAML")
    ok = "\n".join(f"k{i}: {i}" for i in range(900))
    assert len(load_profile_yaml(ok)) == 900


def test_size_limit_is_64_kib() -> None:
    padded = MINIMAL + "#" * (MAX_YAML_BYTES - len(MINIMAL.encode()) - 1) + "\n"
    assert len(padded.encode()) == MAX_YAML_BYTES
    assert ImportProfile.from_yaml(padded).name == "Minimal"
    reject(padded + "#", "E_PROFILE_TOO_LARGE")
    reject((MINIMAL + "#" * MAX_YAML_BYTES).encode(), "E_PROFILE_TOO_LARGE")
    reject("a" * (MAX_YAML_BYTES + 1), "E_PROFILE_TOO_LARGE")


def test_size_is_checked_before_parsing() -> None:
    # A bomb that would be slow if it were parsed: the size check answers first.
    reject("[" * (MAX_YAML_BYTES + 1), "E_PROFILE_TOO_LARGE")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   \n",
        "# only a comment\n",
        "- a\n- b\n",
        "just text",
        "42",
        "a: [unterminated",
        "a: 'unterminated",
        "a: b: c",
        "\t- x",
        f"{MINIMAL}---\n{MINIMAL}",
        "a: \x00",
        "a: \x07bell",
        "a: 2025-01-01",
        "a: ~",
        "a:\n",
        "1: one",
        "? [a, b]\n: c",
        "a: 0x1f\nb: 1_0",
    ],
)
def test_malformed_or_unsupported_yaml(text: str) -> None:
    with pytest.raises(ProfileError) as info:
        ImportProfile.from_yaml(text)
    assert info.value.code in {"E_PROFILE_YAML", "E_PROFILE_VALUE", "E_PROFILE_UNKNOWN_KEY"}


def test_invalid_utf8_and_surrogates() -> None:
    reject(b"\xff\xfe\x00", "E_PROFILE_YAML")
    reject("name: \ud800", "E_PROFILE_YAML")


def test_yaml_error_does_not_quote_the_source() -> None:
    secret = "SECRETVALUE-9876"
    with pytest.raises(ProfileError) as info:
        ImportProfile.from_yaml(f"a: [{secret}\nb: {secret}: {secret}")
    assert secret not in str(info.value) and info.value.__cause__ is None


def test_null_and_timestamp_values_are_rejected() -> None:
    reject(MINIMAL + "description: null\n", "E_PROFILE_YAML")
    reject(MINIMAL + "description: 2025-01-31\n", "E_PROFILE_YAML")


def test_schema_version_checks_through_yaml() -> None:
    reject(MINIMAL.replace("schema: 1", "schema: 2"), "E_SCHEMA_FUTURE", "schema")
    reject(MINIMAL.replace("schema: 1", "schema: '1'"), "E_SCHEMA_FUTURE", "schema")
    reject(MINIMAL.replace("schema: 1\n", ""), "E_PROFILE_VALUE", "schema")


# --------------------------------------------------------------------------- canonical form

ALL_YAML = {**{f"example {k}": v for k, v in EXAMPLES.items()}} | {
    p.name: p.read_text(encoding="utf-8") for p in DEMO_PROFILES
}


@pytest.mark.parametrize("key", sorted(ALL_YAML))
def test_round_trip_keeps_the_fingerprint(key: str) -> None:
    profile = ImportProfile.from_yaml(ALL_YAML[key])
    exported = profile.to_yaml()
    again = ImportProfile.from_yaml(exported)
    assert again == profile
    assert again.to_yaml() == exported
    assert again.sha256() == profile.sha256()
    assert profile.sha256() == hashlib.sha256(exported.encode()).hexdigest()


@pytest.mark.parametrize("key", sorted(ALL_YAML))
def test_canonical_yaml_is_sorted_commentless_and_current(key: str) -> None:
    exported = ImportProfile.from_yaml(ALL_YAML[key]).to_yaml()
    assert "#" not in exported
    assert not re.search(r"(^|\s)[&*!]", exported, re.MULTILINE)
    data = yaml.safe_load(exported)
    assert data["schema"] == 1
    assert list(data) == sorted(data)
    assert exported.endswith("\n") and not exported.endswith("\n\n")


def test_canonical_form_ignores_key_order_and_shorthand() -> None:
    a = ImportProfile.from_yaml(
        "schema: 1\nname: N\nkind: prices\nfile: {type: csv}\ntable: {header: {row: 1}}\n"
        "columns: {date: Date, price: Price, isin: ISIN}\n"
    )
    b = ImportProfile.from_yaml(
        "columns: {isin: {header: ISIN}, price: Price, date: {header: Date}}\n"
        "table: {header: {rows: 1, row: 1}}\nfile: {type: csv}\nkind: prices\nname: N\nschema: 1\n"
        "formats: {date: ['%Y-%m-%d'], decimal: '.'}\n"
    )
    assert a.to_yaml() == b.to_yaml()
    assert a.sha256() == b.sha256()


def test_different_profiles_have_different_fingerprints() -> None:
    shas = {ImportProfile.from_yaml(t).sha256() for t in ALL_YAML.values()}
    assert len(shas) == len(ALL_YAML)


@pytest.mark.parametrize("raw", ["0.5", "1", "2.50", "0", "5", "0.0001", "3.14"])
def test_decimal_tolerance_round_trips(raw: str) -> None:
    text = MINIMAL.replace("kind: prices", "kind: transactions").replace(
        "columns: {date: Date, price: Price, isin: ISIN}",
        "columns: {date: Date, price: Price, isin: ISIN, units: Units}\n"
        "types: {otherwise: buy}\n"
        f"transfers: {{amount_tolerance_pct: {raw}}}",
    )
    profile = ImportProfile.from_yaml(text)
    assert profile.transfers is not None
    again = ImportProfile.from_yaml(profile.to_yaml())
    assert again.transfers == profile.transfers
    assert again.sha256() == profile.sha256()


def test_special_characters_round_trip() -> None:
    text = MINIMAL.replace(
        "name: Minimal", "name: \"Caf\u00e9: 'x' # not a comment & more | > - !\""
    )
    profile = ImportProfile.from_yaml(text)
    assert ImportProfile.from_yaml(profile.to_yaml()).name == profile.name
    spaced = MINIMAL.replace(
        "columns: {", "columns: {description: {join: [a, b], separator: ' '}, "
    )
    spaced = spaced.replace("kind: prices", "kind: cash").replace("Price, isin: ISIN", "Price")
    spaced = spaced.replace("price:", "amount:")
    profile2 = ImportProfile.from_yaml(spaced)
    assert ImportProfile.from_yaml(profile2.to_yaml()) == profile2


def test_export_uses_aliases_and_drops_nulls() -> None:
    data = yaml.safe_load(ImportProfile.from_yaml(MINIMAL).to_yaml())
    assert "schema" in data and "schema_version" not in data
    assert "description" not in data and "match" not in data


# --------------------------------------------------------------------------- fuzzing


def _exercise(text: str) -> None:
    """Only ProfileError may escape; anything accepted must round trip to the same hash."""
    try:
        profile = ImportProfile.from_yaml(text)
    except ProfileError:
        return
    exported = profile.to_yaml()
    assert ImportProfile.from_yaml(exported).sha256() == profile.sha256()


SEEDS = [MINIMAL, *EXAMPLES.values(), *(p.read_text(encoding="utf-8") for p in DEMO_PROFILES)]
_YAML_CHARS = "{}[]:,&*!#|>'\"%@`-?~\n \t0123456789abcxyz<=\\"


@st.composite
def mutated_documents(draw: st.DrawFn) -> str:
    text = draw(st.sampled_from(SEEDS))
    for _ in range(draw(st.integers(min_value=1, max_value=6))):
        pos = draw(st.integers(min_value=0, max_value=len(text)))
        op = draw(st.sampled_from(["insert", "delete", "replace", "dup_line"]))
        piece = draw(st.text(alphabet=_YAML_CHARS, min_size=1, max_size=8))
        if op == "insert":
            text = text[:pos] + piece + text[pos:]
        elif op == "delete":
            text = text[:pos] + text[pos + len(piece) :]
        elif op == "replace":
            text = text[:pos] + piece + text[pos + len(piece) :]
        else:
            lines = text.split("\n")
            i = pos % len(lines)
            lines.insert(i, lines[i])
            text = "\n".join(lines)
    return text


_json_leaf = st.one_of(
    st.integers(min_value=-5, max_value=300),
    st.booleans(),
    st.text(max_size=12),
    st.sampled_from(["none", "right", "csv", "buy", "date", "units", "%d/%m/%Y"]),
)
_json_tree = st.recursive(
    _json_leaf,
    lambda c: st.one_of(
        st.lists(c, max_size=4), st.dictionaries(st.text(max_size=8), c, max_size=5)
    ),
    max_leaves=25,
)
_FUZZ = dict(
    deadline=None, suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large]
)


@settings(max_examples=300, **_FUZZ)
@given(st.one_of(st.text(max_size=400), mutated_documents()))
def test_fuzz_loader_quick(text: str) -> None:
    _exercise(text)


@settings(max_examples=100, **_FUZZ)
@given(_json_tree)
def test_fuzz_mapping_quick(tree: object) -> None:
    if isinstance(tree, dict):
        try:
            ImportProfile.from_mapping({"schema": 1, **tree})
        except ProfileError:
            pass
    else:
        _exercise(yaml.safe_dump(tree))


@pytest.mark.slow
@settings(max_examples=10_000, **_FUZZ)
@given(
    st.one_of(
        st.text(max_size=2_000),
        st.binary(max_size=300).map(lambda b: b.decode("latin-1")),
        mutated_documents(),
    )
)
def test_fuzz_loader_10000(text: str) -> None:
    _exercise(text)
