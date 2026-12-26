"""SPEC 5.1: no float in app/core/calc (complements the semgrep rule `caudal.no-float-in-calc`
so that it also runs where semgrep is not installed)."""

from __future__ import annotations

import io
import tokenize
from pathlib import Path

CALC = Path(__file__).resolve().parents[2] / "app" / "core" / "calc"


def test_no_float_literals_or_names_in_calc() -> None:
    offenders: list[str] = []
    for path in sorted(CALC.glob("*.py")):
        tokens = tokenize.generate_tokens(io.StringIO(path.read_text("utf-8")).readline)
        for tok in tokens:
            is_float_number = tok.type == tokenize.NUMBER and any(c in tok.string for c in ".eE")
            is_float_name = tok.type == tokenize.NAME and tok.string == "float"
            if (is_float_number and not tok.string.lower().startswith("0x")) or is_float_name:
                offenders.append(f"{path.name}:{tok.start[0]}")
    assert offenders == []
