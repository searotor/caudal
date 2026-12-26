"""``match``: which verified profiles an uploaded file could be read with (IMPORT_PROFILES 4).

A profile is *proposed* when every ``match.headers`` entry is a column name of the detected
header and every ``match.cells`` entry holds the text it expects (first selected sheet). The user
always confirms; nothing here chooses a profile. Comparisons use ``normalize_text``.
"""

from __future__ import annotations

from app.imports.cells import cell_text
from app.imports.extract import detect_header_names, select_profile_sheets
from app.imports.profile import ImportProfile
from app.imports.textnorm import normalize_text
from app.imports.types import Workbook


def profile_matches(wb: Workbook, profile: ImportProfile) -> bool:
    """True if ``profile.match`` is satisfied by ``wb`` (a profile without ``match`` never is)."""
    spec = profile.match
    if spec is None:
        return False
    book = select_profile_sheets(wb, profile)
    if not book.sheets:
        return False
    rows = book.sheets[0].rows
    for cond in spec.cells:
        if cond.row > len(rows) or cond.column > len(rows[cond.row - 1]):
            return False
        text = normalize_text(cell_text(rows[cond.row - 1][cond.column - 1]))
        if cond.equals is not None and text != normalize_text(cond.equals):
            return False
        if cond.starts_with is not None and not text.startswith(normalize_text(cond.starts_with)):
            return False
    if spec.headers:
        names = detect_header_names(profile, rows)
        if names is None:
            return False
        present = set(names)
        if not all(normalize_text(h) in present for h in spec.headers):
            return False
    return True
