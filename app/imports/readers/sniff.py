"""File type detection by content (SPEC 6 step 1, THREAT_MODEL SUB-S1)."""

from __future__ import annotations

import re

from app.imports.readers._common import unsupported
from app.imports.types import FileType

_XLSX_MAGIC = b"PK\x03\x04"
_CONTENT_TYPES = b"[Content_Types].xml"
TAIL_BYTES = 65_536  # the end of a zip holds its central directory: every part name
_OLE2_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
_BOMS = (b"\xef\xbb\xbf",)
_UTF16_BOMS = (b"\xff\xfe", b"\xfe\xff")
_XML_DECL = re.compile(rb"<\?xml[^>]{0,200}\?>")
_CLIENT_TAG = re.compile(rb"<client[\s>/]")
_WS = b" \t\r\n\x0b\x0c"
_MAX_COMMENTS = 2_000
_MAX_COMMENT_BYTES = 2_000
_TABLE = re.compile(rb"<table[\s>/]", re.IGNORECASE)
_TABLE_END = re.compile(rb"</table\s{0,5}>", re.IGNORECASE)
_BAD_CONTROLS = bytes(b for b in range(32) if b not in (9, 10, 13, 12))


def _skip_ws(body: bytes, pos: int) -> int:
    while pos < len(body) and body[pos] in _WS:
        pos += 1
    return pos


def _is_pp_root(body: bytes) -> bool:
    """Prolog (declaration, comments) followed by ``<client``; a linear scan, no backtracking."""
    pos = _skip_ws(body, 0)
    decl = _XML_DECL.match(body, pos)
    if decl:
        pos = _skip_ws(body, decl.end())
    for _ in range(_MAX_COMMENTS):
        if not body.startswith(b"<!--", pos):
            break
        end = body.find(b"-->", pos + 4)
        if end < 0 or end - (pos + 4) > _MAX_COMMENT_BYTES:
            return False
        pos = _skip_ws(body, end + 3)
    return _CLIENT_TAG.match(body, pos) is not None


def sniff(head: bytes, tail: bytes = b"") -> FileType:
    """Detect the type from the first bytes (at least a few KiB; 8 KiB is recommended).

    Raises ``UnsupportedFile`` when nothing matches. The readers validate the whole structure
    afterwards; this only chooses the reader. ``tail`` is the end of the file (up to
    ``TAIL_BYTES``): a zip lists all its part names in the central directory at the end, so an
    XLSX whose ``[Content_Types].xml`` is stored last (openpyxl, for instance) is recognised too.
    """
    if head.startswith(_XLSX_MAGIC):
        if _CONTENT_TYPES in head or _CONTENT_TYPES in tail:
            return FileType.XLSX
        raise unsupported("zip")
    if head.startswith(_OLE2_MAGIC):
        return FileType.XLS
    if not head:
        raise unsupported("empty")
    if head.startswith(_UTF16_BOMS):
        # UTF-16 text (decoding is checked by the reader): a page with a table, or else text
        text = head[: len(head) - len(head) % 2].decode("utf-16", errors="replace")
        if text.lstrip(" \t\r\n\x0c\ufeff").startswith("<") and _TABLE.search(
            text.encode("ascii", errors="replace")
        ):
            return FileType.HTML_TABLE
        return FileType.CSV
    body = head
    for bom in _BOMS:
        if body.startswith(bom):
            body = body[len(bom) :]
    stripped = body.lstrip(b" \t\r\n\x0c")
    if stripped.startswith(b"<"):
        if _is_pp_root(body):
            return FileType.PP_XML
        if _TABLE.search(body) or _TABLE_END.search(tail):  # a long <head> hides the table
            return FileType.HTML_TABLE
        raise unsupported("markup")
    if body.translate(None, _BAD_CONTROLS) != body or b"\x7f" in body:
        raise unsupported("binary")
    return FileType.CSV
