"""Type rules added from the trial preview of a profile (IMPORT_PROFILES 17 bis, 0.1.0.dev10).

The verification screen lists the type texts of the file without a rule; the administrator
chooses a movement type for each and they become ``equals`` rules at the end of ``types.rules``.
The result is validated as any profile (pydantic, ``extra="forbid"``): no code, no patterns.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Final

from app.imports.profile import ImportProfile, load_profile_yaml
from app.imports.types import ImportError_

RULES_PER_CALL: Final = 50
E_PROFILE_NO_TYPES: Final = "E_PROFILE_NO_TYPES"


def add_type_rules(profile: ImportProfile, rules: Sequence[tuple[str, str]]) -> ImportProfile:
    """``profile`` with an ``equals`` rule for each ``(text, type)``; a text that already has an
    ``equals`` rule (same text, case-insensitive) is left as it is. Raises ``ProfileError`` if the
    result is not a valid profile (a type the kind does not allow, a text too long...)."""
    if len(rules) > RULES_PER_CALL:
        raise ImportError_("E_RANGE", "rules")
    data: dict[str, Any] = dict(load_profile_yaml(profile.to_yaml()))
    types = data.get("types")
    if not isinstance(types, dict):
        raise ImportError_(E_PROFILE_NO_TYPES)
    current = list(types.get("rules") or [])
    known = {
        str(r.get("equals")).casefold()
        for r in current
        if isinstance(r, dict) and r.get("equals") is not None
    }
    for text, kind in rules:
        if text.casefold() in known:
            continue
        known.add(text.casefold())
        current.append({"equals": text, "type": kind})
    types["rules"] = current
    profile = ImportProfile.from_mapping(data)
    # the stored text must still load with the limits of the YAML loader (size, scalars)
    return ImportProfile.from_yaml(profile.to_yaml())
