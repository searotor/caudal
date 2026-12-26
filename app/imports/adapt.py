"""Adapt a profile to another file type of the same statement (IMPORT_PROFILES § 17 ter).

A bank often lets its users download one statement as a web page with an ``.xls`` name, as a
real workbook or as text. A profile made from one of them cannot read the others: the type is
checked by content (SPEC 6 step 1). ``adapt_profile`` builds a copy for the type of a given
file. It keeps the columns, rules, types, sections and accounts of the profile, and changes:

* ``file``: the type of the file, the table (sheet) where the header of the profile is found, and
  for text the delimiter and encoding detected;
* ``formats``: the date and number formats read from the cells of the file (a workbook gives
  typed dates and numbers, a page or a text gives text); Excel serial dates only stay in a
  workbook.

It is pure: the caller installs the copy as ``unverified``, so it is checked on the verification
screen with a trial preview before anything is imported.
"""

from __future__ import annotations

from typing import Any, Final

from app.imports.assistant import ProfileAssistant
from app.imports.extract import detect_header_names
from app.imports.match import profile_matches
from app.imports.profile import ImportProfile, load_profile_yaml
from app.imports.textnorm import normalize_text
from app.imports.types import FileType, ImportError_, ProfileError, Workbook

ADAPTABLE: Final = frozenset({FileType.CSV, FileType.XLS, FileType.XLSX, FileType.HTML_TABLE})
NAME_MAX: Final = 80
_SUFFIX: Final = {
    FileType.CSV: "CSV",
    FileType.XLS: "XLS",
    FileType.XLSX: "XLSX",
    FileType.HTML_TABLE: "web",
}
E_PROFILE_ADAPT: Final = "E_PROFILE_ADAPT"
# The work runs in the main process on a workbook the sandbox already read: bounded by cells and,
# for the proposals of an upload, by the number of profiles tried.
ADAPT_CELLS_MAX: Final = 2_000_000
ADAPT_CANDIDATES_MAX: Final = 10


def can_adapt(profile: ImportProfile, file_type: FileType) -> bool:
    """Another type of the same family (a ``prices`` profile too)."""
    return (
        file_type in ADAPTABLE
        and FileType(profile.file.type) in ADAPTABLE
        and (profile.file.type != file_type.value)
    )


def _with_sheet(profile: ImportProfile, data: dict[str, Any], index: int) -> ImportProfile:
    file = dict(data["file"])
    file["sheets"] = {"index": index}
    return ImportProfile.from_mapping({**data, "file": file})


def _header_found(profile: ImportProfile, book: Workbook, index: int) -> bool:
    rows = book.sheets[index - 1].rows
    names = detect_header_names(profile, rows)
    if names is None:
        return isinstance(profile.table.header, str)  # a profile without header: any table
    if profile.match is not None and profile.match.headers:
        present = set(names)
        return all(normalize_text(h) in present for h in profile.match.headers)
    return True


def adapt_profile(
    profile: ImportProfile,
    book: Workbook,
    *,
    delimiter: str | None = None,
    encoding: str | None = None,
    with_formats: bool = True,
) -> ImportProfile:
    """The copy of ``profile`` for ``book`` (read with every sheet). ``delimiter`` and
    ``encoding`` are the ones a CSV was read with. Raises ``E_PROFILE_ADAPT`` when the type is
    not adaptable or no table of the file has the header of the profile."""
    target = book.file_type
    if not can_adapt(profile, target) or not book.sheets:
        raise ImportError_(E_PROFILE_ADAPT, "type")
    if sum(len(r) for sheet in book.sheets for r in sheet.rows) > ADAPT_CELLS_MAX:
        raise ImportError_(E_PROFILE_ADAPT, "size")
    data = _plain(profile)
    file: dict[str, Any] = {"type": target.value}
    if target is FileType.CSV:
        file.update(delimiter=delimiter or ",", encoding=encoding)
        if "quote" in data["file"]:
            file["quote"] = data["file"]["quote"]
    data["file"] = {k: v for k, v in file.items() if v is not None}
    # the formats of the new file (a workbook gives typed cells, the others text)
    formats = dict(data.get("formats", {}))
    if target not in (FileType.XLS, FileType.XLSX):
        formats.pop("excel_serial_dates", None)
    data["formats"] = formats
    try:
        base = ImportProfile.from_mapping(data)
    except ProfileError:
        raise ImportError_(E_PROFILE_ADAPT, "schema") from None
    for index in range(1, len(book.sheets) + 1):
        try:
            candidate = _with_sheet(base, data, index)
        except ProfileError:
            raise ImportError_(E_PROFILE_ADAPT, "schema") from None
        if not _header_found(candidate, book, index):
            continue
        return _with_formats(candidate, book, index) if with_formats else candidate
    raise ImportError_(E_PROFILE_ADAPT, "header")


def _with_formats(profile: ImportProfile, book: Workbook, index: int) -> ImportProfile:
    data = _plain(profile)
    try:
        proposal = ProfileAssistant(book, sheet=index).propose(profile.kind)
    except ImportError_:
        return profile
    formats = dict(data.get("formats", {}))
    if proposal.date_formats:
        merged = list(dict.fromkeys([*proposal.date_formats, *formats.get("date", ())]))
        formats["date"] = merged[:4]
    if proposal.month_names is not None:
        formats["month_names"] = proposal.month_names
    if proposal.decimal is not None:
        formats["decimal"] = proposal.decimal
        formats["thousands"] = proposal.thousands or "none"
        if proposal.negative:
            formats["negative"] = list(
                dict.fromkeys([*proposal.negative, *formats.get("negative", ())])
            )
    data["formats"] = formats
    data["name"] = _name(profile.name, book.file_type)
    try:
        return ImportProfile.from_mapping(data)
    except ProfileError:
        raise ImportError_(E_PROFILE_ADAPT, "formats") from None


def _plain(profile: ImportProfile) -> dict[str, Any]:
    """The profile as its canonical YAML reads back (what ``from_mapping`` validates)."""
    return dict(load_profile_yaml(profile.to_yaml()))


def _name(name: str, target: FileType) -> str:
    suffix = f" ({_SUFFIX[target]})"
    return name[: NAME_MAX - len(suffix)].rstrip() + suffix


def adaptable_fits(profile: ImportProfile, book: Workbook) -> bool:
    """For the proposals of an upload: the profile would adapt to ``book`` and its ``match``
    (which only proposes) fits the table found."""
    if profile.match is None or not can_adapt(profile, book.file_type):
        return False
    try:
        adapted = adapt_profile(profile, book, with_formats=False)  # the header is enough
    except ImportError_:
        return False
    return profile_matches(book, adapted)


__all__ = [
    "ADAPTABLE",
    "ADAPT_CANDIDATES_MAX",
    "ADAPT_CELLS_MAX",
    "E_PROFILE_ADAPT",
    "adapt_profile",
    "adaptable_fits",
    "can_adapt",
]
