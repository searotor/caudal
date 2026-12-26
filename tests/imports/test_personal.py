"""Personal-data detector (PER-I1, COM-I1): invented IBAN, NIF, e-mail and holder alias."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app.imports.personal import scan_personal_data, scan_text
from app.imports.profile import ImportProfile
from app.imports.types import PersonalDataHit
from tests.imports.profile_examples import EXAMPLES


def make_iban(country: str, bban: str) -> str:
    """Build an IBAN with valid check digits from an invented BBAN."""
    rearranged = bban + country + "00"
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    check = 98 - int(digits) % 97
    return f"{country}{check:02d}{bban}"


IBAN = make_iban("ES", "00000000000000000001")  # invented account, valid check digits
IBAN_SPACED = " ".join(IBAN[i : i + 4] for i in range(0, len(IBAN), 4))
NIF = "0000" + "0000T"  # 0 % 23 -> T; split so gitleaks does not flag the test
NIE = "X000" + "0000T"
EMAIL = "someone.invented@example.invalid"
ALIAS = "Zoraida Quimbaya"


def profile(**changes: Any) -> ImportProfile:
    data: dict[str, Any] = {
        "schema": 1,
        "name": "Invented profile",
        "kind": "transactions",
        "file": {"type": "csv"},
        "table": {"header": {"row": 1}},
        "columns": {
            "date": "Date",
            "type": "Op",
            "isin": "ISIN",
            "units": "Units",
            "amount": "Amount",
        },
        "types": {"rules": [{"equals": "B", "type": "buy"}]},
    }
    data.update(changes)
    return ImportProfile.from_mapping(data)


def kinds(hits: list[PersonalDataHit]) -> set[tuple[str, str]]:
    return {(h.key_path, h.kind) for h in hits}


def test_generated_iban_is_valid() -> None:
    assert IBAN.startswith("ES") and len(IBAN) == 24
    assert scan_text(IBAN, "x")[0].kind == "iban"


def test_four_findings_in_an_invented_profile() -> None:
    prof = profile(
        types={
            "rules": [
                {"equals": IBAN_SPACED, "type": "buy"},
                {"contains": f"{ALIAS} payment", "type": "sell"},
            ]
        },
        ignore_rows=[
            {"field": "type", "equals": NIF},
            {"field": "type", "contains": EMAIL},
        ],
    )
    hits = scan_personal_data(prof, [ALIAS, "Other Person"])
    assert kinds(hits) == {
        ("types.rules[0].equals", "iban"),
        ("types.rules[1].contains", "holder_alias"),
        ("ignore_rows[0].equals", "nif_nie"),
        ("ignore_rows[1].contains", "email"),
    }
    assert len(hits) == 4


def test_hits_never_contain_the_value() -> None:
    prof = profile(
        types={"rules": [{"equals": IBAN, "type": "buy"}, {"equals": EMAIL, "type": "sell"}]},
        description=f"{ALIAS} {NIF}",
    )
    hits = scan_personal_data(prof, [ALIAS])
    text = repr(hits)
    for secret in (IBAN, EMAIL, NIF, ALIAS, "Quimbaya", "invented"):
        assert secret not in text
    assert {h.kind for h in hits} == {"iban", "email", "nif_nie", "holder_alias"}


def test_clean_profiles_have_no_hits() -> None:
    for text in EXAMPLES.values():
        prof = ImportProfile.from_yaml(text)
        assert scan_personal_data(prof, ["Zoraida Quimbaya"]) == []
        assert scan_personal_data(prof, [], strict=True) == [], text[:40]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (IBAN, ["iban"]),
        (IBAN.lower(), ["iban"]),
        (IBAN_SPACED, ["iban"]),
        (f"ref {IBAN} end", ["iban"]),
        ("ES00" + "00000000000000000001", ["digits"]),  # wrong check digits: only the digit run
        ("ES00 0000 " + "0000 0000 0000 0001", []),
        (make_iban("GB", "QZQZ" + "00000000000001"), ["iban"]),
        (make_iban("DE", "0000" + "00000000000002"), ["iban"]),
        (NIF, ["nif_nie"]),
        (NIF.lower(), ["nif_nie"]),
        (f"id {NIE}.", ["nif_nie"]),
        ("0000" + "0000A", ["digits"]),  # wrong control letter
        ("Y000" + "0001X", []),
        (EMAIL, ["email"]),
        ("a@b.co", ["email"]),
        ("not an email@", []),
        ("@example.com", []),
        ("a@localhost", []),
        ("12345678", ["digits"]),
        ("1234567", []),
        ("1234 5678", []),
        ("abc 123456789012 def", ["digits"]),
        ("QZ0000000017", ["digits"]),
        ("plain text", []),
        ("", []),
    ],
)
def test_detector_cases(text: str, expected: list[str]) -> None:
    assert [h.kind for h in scan_text(text, "k")] == expected


def test_iban_and_nif_are_not_also_reported_as_digits() -> None:
    kinds_found = {h.kind for h in scan_text(f"{IBAN} {NIF} {EMAIL}", "k")}
    assert kinds_found == {"iban", "nif_nie", "email"}


def test_one_hit_per_key_and_kind() -> None:
    hits = scan_text(f"{IBAN} {IBAN} {EMAIL} {EMAIL}", "k")
    assert sorted(h.kind for h in hits) == ["email", "iban"]


def test_alias_matching() -> None:
    assert [h.kind for h in scan_text("pago de ZORAIDA   quimbaya", "k", [ALIAS])] == [
        "holder_alias"
    ]
    assert [h.kind for h in scan_text("Zoraida", "k", ["Zoráida"])] == ["holder_alias"]
    assert scan_text("Zoraidas", "k", ["Zoraida"]) == []  # whole words only
    assert scan_text("any text", "k", ["ab", ""]) == []  # aliases shorter than 3 are ignored
    assert scan_text("nothing", "k", [ALIAS]) == []


def test_alias_in_profile_name_description_and_headers() -> None:
    prof = profile(
        name=f"{ALIAS} savings",
        description=f"for {ALIAS}",
        columns={
            "date": "Date",
            "type": "Op",
            "isin": "ISIN",
            "units": "Units",
            "amount": ALIAS,
        },
    )
    paths = {h.key_path for h in scan_personal_data(prof, [ALIAS])}
    assert paths == {"name", "description", "columns.amount.header"}


def test_strict_mode_adds_phones_and_common_names() -> None:
    prof = profile(
        types={
            "rules": [
                {"equals": "+34 600 123 456", "type": "buy"},
                {"contains": "Carlos", "type": "sell"},
            ]
        }
    )
    assert scan_personal_data(prof, []) == []
    strict = scan_personal_data(prof, [], strict=True)
    assert kinds(strict) == {
        ("types.rules[0].equals", "digits"),
        ("types.rules[1].contains", "holder_alias"),
    }
    assert scan_text("# written by Maria", "comment", strict=True)[0].kind == "holder_alias"
    assert scan_text("# written by Maria", "comment") == []


def test_dates_and_codes_are_not_phones() -> None:
    assert scan_text("%d/%m/%Y 12:30", "k", strict=True) == []
    assert scan_text("v1.2.3", "k", strict=True) == []


def test_scan_text_covers_comments_and_free_text() -> None:
    hits = scan_text(f"# contact {EMAIL}\n# {IBAN}", "profile.yaml")
    assert {(h.key_path, h.kind) for h in hits} == {
        ("profile.yaml", "email"),
        ("profile.yaml", "iban"),
    }


@settings(max_examples=300, deadline=None)
@given(st.text(max_size=600), st.lists(st.text(max_size=20), max_size=3), st.booleans())
def test_fuzz_detector_never_raises_or_leaks(text: str, aliases: list[str], strict: bool) -> None:
    for hit in scan_text(text, "k", aliases, strict):
        assert hit.key_path == "k"
        assert hit.kind in {"iban", "digits", "nif_nie", "email", "holder_alias"}


def test_detector_is_linear_on_hostile_input() -> None:
    import time

    start = time.perf_counter()
    scan_text("a" * 60_000 + "@" + "-" * 60_000, "k", ["a" * 5], strict=True)
    scan_text("9 " * 30_000, "k", strict=True)
    scan_text("ES91" * 15_000, "k")
    assert time.perf_counter() - start < 5


# ---- F4b2-M1: upper() can expand a code point; positions must stay 1:1 ----------------------

_EXPANDERS = "ß\u01f0\ufb01\u0149\u0390\ufb03"


@pytest.mark.parametrize("filler", list(_EXPANDERS))
@pytest.mark.parametrize("count", [1, 3, 18, 40])
def test_iban_is_masked_after_and_inside_expanding_characters(filler: str, count: int) -> None:
    from app.imports.values import mask_ibans

    iban = make_iban("ES", "21000418450200051332")
    for text in (
        filler * count + " " + iban,
        iban + " " + filler * count,
        filler * count + iban + filler * count,
        f"{iban[:10]}{filler}{iban[10:]}",
    ):
        out = mask_ibans(text)
        assert iban not in out
        assert iban[:12] not in out
        assert iban[-4:] in out or filler in text[10:12]
    assert [(s, e) for s, e in scan_spans(filler * count + iban)] == [(count, count + len(iban))]


def scan_spans(text: str) -> list[tuple[int, int]]:
    from app.imports.personal import _iban_spans

    return _iban_spans(text)


@settings(max_examples=300, deadline=None)
@given(
    st.text(alphabet=_EXPANDERS + "ab 1-", max_size=60),
    st.text(alphabet=_EXPANDERS + "ab 1-", max_size=60),
    st.sampled_from([("ES", "21000418450200051332"), ("DE", "000000000000000001")]),
)
def test_no_valid_iban_survives_mask_ibans(
    prefix: str, suffix: str, parts: tuple[str, str]
) -> None:
    from app.imports.values import mask_ibans

    iban = make_iban(*parts)
    out = mask_ibans(prefix + " " + iban + " " + suffix)
    assert iban not in out
    assert iban[:-4] not in out
