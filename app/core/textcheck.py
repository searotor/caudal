"""Characters that no free text should carry (audit 2026-12, D-1): one rule for the request models
and the readers."""

from __future__ import annotations

import unicodedata
from typing import Annotated, Final

from pydantic import AfterValidator, BeforeValidator
from pydantic_core import PydanticCustomError

_UNSAFE_CATEGORIES: Final = frozenset({"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"})
BIDI_CONTROLS: Final = frozenset(
    "\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069"
)
TEXT_CHARS_ERROR: Final = "text_chars"
_LINE_CONTROLS: Final = frozenset("\t\r\n")


# Unicode `Default_Ignorable_Code_Point` (Python has no property for it) plus the blank braille
# pattern: characters that take no visible space (audit H3-2).
_INVISIBLE: Final = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5),
    (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x2800, 0x2800),
    (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
)  # fmt: skip


def is_invisible(char: str) -> bool:
    """A character that is not seen: default-ignorable, or the blank braille pattern."""
    code = ord(char)
    return code >= 0xAD and any(low <= code <= high for low, high in _INVISIBLE)


def is_noncharacter(char: str) -> bool:
    """U+FDD0-U+FDEF and the last two code points of every plane (U+FFFE, U+FFFF...)."""
    code = ord(char)
    return 0xFDD0 <= code <= 0xFDEF or code & 0xFFFE == 0xFFFE


def is_unstorable(char: str) -> bool:
    """A lone surrogate or a noncharacter."""
    return unicodedata.category(char) == "Cs" or is_noncharacter(char)


def has_unsafe_chars(value: str, *, multiline: bool = False) -> bool:
    """A control, format, surrogate, private-use or unassigned character, or a line or paragraph
    separator (the set of the import profiles). A name also refuses invisible characters and
    needs a visible letter, number, punctuation mark or symbol. ``multiline`` (notes) allows tab
    and line breaks."""
    for char in value:
        if multiline and char in _LINE_CONTROLS:
            continue
        if unicodedata.category(char) in _UNSAFE_CATEGORIES:
            return True
        if not multiline and is_invisible(char):
            return True
    return (
        bool(value)
        and not multiline
        and not any(unicodedata.category(char)[0] in "LNPS" for char in value)
    )


def _nfc(value: object) -> object:
    """One spelling for each name (audit H3-4), before the length limits count it (audit H4-4)."""
    return unicodedata.normalize("NFC", value) if isinstance(value, str) else value


def _plain(value: str) -> str:
    if has_unsafe_chars(value):
        raise PydanticCustomError(TEXT_CHARS_ERROR, "E_TEXT_CHARS")
    return value


def _plain_lines(value: str) -> str:
    if has_unsafe_chars(value, multiline=True):
        raise PydanticCustomError(TEXT_CHARS_ERROR, "E_TEXT_CHARS")
    return value


# The shared validator of the request models: names and short texts; notes may also hold tabs
# and line breaks. Both store the NFC form.
PlainText = Annotated[str, BeforeValidator(_nfc), AfterValidator(_plain)]
NoteText = Annotated[str, BeforeValidator(_nfc), AfterValidator(_plain_lines)]
