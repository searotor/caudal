"""Type rules added from the trial preview (IMPORT_PROFILES 17 bis)."""

from __future__ import annotations

import pytest

from app.imports.profile import ImportProfile, ProfileError
from app.imports.type_rules import add_type_rules
from app.imports.types import ImportError_
from tests.imports.test_adapt_profile import XLSX_PROFILE
from tests.imports.test_service_kinds import CASH_PROFILE


def test_rules_are_appended_once() -> None:
    profile = ImportProfile.from_yaml(XLSX_PROFILE)
    before = len(profile.types.rules) if profile.types else 0
    out = add_type_rules(profile, [("COMPRA", "buy"), ("VENTA", "sell"), ("compra", "sell")])
    assert out.types is not None
    added = out.types.rules[before:]
    assert [(r.equals, r.type) for r in added] == [("COMPRA", "buy"), ("VENTA", "sell")]
    again = add_type_rules(out, [("COMPRA", "buy")])
    assert again.sha256() == out.sha256()  # nothing new


def test_a_type_the_kind_does_not_allow_is_refused() -> None:
    profile = ImportProfile.from_yaml(CASH_PROFILE)  # cash: no buy
    with pytest.raises(ProfileError):
        add_type_rules(profile, [("COMPRA", "buy")])
    ok = add_type_rules(profile, [("Card fee", "fee")])
    assert ok.types is not None and ok.types.rules[-1].equals == "Card fee"


def test_limits() -> None:
    profile = ImportProfile.from_yaml(XLSX_PROFILE)
    with pytest.raises(ImportError_) as exc:
        add_type_rules(profile, [(f"T{i}", "buy") for i in range(51)])
    assert exc.value.code == "E_RANGE"
    with pytest.raises(ProfileError):
        add_type_rules(profile, [("x" * 101, "buy")])


def test_a_profile_that_would_no_longer_load_is_refused() -> None:
    profile = ImportProfile.from_yaml(XLSX_PROFILE)
    code = None
    for n in range(6):  # 300 long rules pass the size limit of the YAML loader
        texts = [(f"{n:02d}{i:02d}" + "é" * 96, "buy") for i in range(50)]
        try:
            profile = add_type_rules(profile, texts)
        except ProfileError as exc:
            code = exc.code
            break
    assert code in {"E_PROFILE_TOO_LARGE", "E_PROFILE_LIMIT"}
    ImportProfile.from_yaml(profile.to_yaml())  # the last one kept still loads
