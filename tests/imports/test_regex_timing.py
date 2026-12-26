"""ReDoS guard (SUB-D5): every regular expression of app/imports stays linear on hostile text.

The generic test discovers the module-level compiled patterns, so a new expression is covered
without touching this file.
"""

from __future__ import annotations

import contextlib
import importlib
import pkgutil
import re
import time

import pytest

import app.imports as imports_pkg
from app.imports import assistant
from app.imports.readers.sniff import sniff
from app.imports.types import FileType, UnsupportedFile

LIMIT_SECONDS = 0.1
SIZE = 4_096


def _patterns() -> list[tuple[str, re.Pattern[str] | re.Pattern[bytes]]]:
    found = []
    for info in pkgutil.walk_packages(imports_pkg.__path__, "app.imports."):
        module = importlib.import_module(info.name)
        for name, value in vars(module).items():
            if isinstance(value, re.Pattern):
                found.append((f"{info.name}.{name}", value))
    return found


def _hostile(n: int = SIZE) -> list[str]:
    return [
        "1" + " " * (n - 2) + "x",
        "1" * (n - 1) + "x",
        "1 " * (n // 2) + "x",
        "a" * n,
        "A" * (n - 1) + "!",
        "0" * (n - 1) + "\u00e9",
        "<" * n,
        "<!---->" * (n // 7),
        "<!--" * (n // 4),
        "<tr" * (n // 3),
        "<client" + " " * (n - 8),
        "-" * n,
        "(" * n,
        ".," * (n // 2) + "x",
        "1.2.3." * (n // 6) + "x",
        "+" + " " * (n - 2) + "1",
        "x" * (n // 2) + "1" * (n // 2),
        "1-" * (n // 2),
        ("12" + " ") * (n // 3) + "?",
        "ES" + "0" * (n - 3) + "-",
        "[" * n,
        '"' * n,
        "\\" * n,
        "_" * n,
        "\t" * n,
        "\u00a0" * n,
    ]


def test_there_are_patterns_to_check() -> None:
    names = [n for n, _ in _patterns()]
    assert len(names) >= 20
    assert "app.imports.readers.sniff._CLIENT_TAG" in names
    assert "app.imports.assistant._NUM_LIKE" in names


@pytest.mark.parametrize(
    ("name", "pattern"), _patterns(), ids=lambda v: v if isinstance(v, str) else ""
)
def test_every_regex_is_linear_on_pathological_text(
    name: str, pattern: re.Pattern[str] | re.Pattern[bytes]
) -> None:
    for text in _hostile():
        subject: str | bytes = text if isinstance(pattern.pattern, str) else text.encode("utf-8")
        for prefix in ("", "x"):
            data = (prefix.encode() if isinstance(subject, bytes) else prefix) + subject
            start = time.perf_counter()
            pattern.match(data)  # type: ignore[arg-type]
            pattern.search(data)  # type: ignore[arg-type]
            pattern.fullmatch(data)  # type: ignore[arg-type]
            for _ in pattern.finditer(data):  # type: ignore[arg-type]
                pass
            elapsed = time.perf_counter() - start
            assert elapsed < LIMIT_SECONDS, f"{name}: {elapsed:.3f}s on {text[:12]!r}..."


def _timed(fn: object, *args: object) -> tuple[object, float]:
    start = time.perf_counter()
    result = fn(*args)  # type: ignore[operator]
    return result, time.perf_counter() - start


def test_sniff_prolog_is_linear_and_still_recognised() -> None:
    for body in (
        b"<!---->" * 1170,
        b"<!--" * 2000,
        b"<!-- " * 1600 + b"-->",
        b"<!--" + b"-" * 8000,
        b"<?xml " + b"a" * 190 + b"?>" + b"<!---->" * 1100,
        b" \n" * 4000,
        b"<" * 8192,
    ):
        for head in (body, b"\xef\xbb\xbf" + body):
            start = time.perf_counter()
            with contextlib.suppress(UnsupportedFile):
                sniff(head[:8192])
            assert time.perf_counter() - start < LIMIT_SECONDS


def test_sniff_still_recognises_client_after_prolog_and_comments() -> None:
    assert sniff(b'<client version="68">') is FileType.PP_XML
    assert sniff(b'\n \t<?xml version="1.0" encoding="UTF-8"?>\n<client>') is FileType.PP_XML
    assert sniff(b"<!-- a -->\n<!-- b -->\r\n<client/>") is FileType.PP_XML
    assert sniff(b'<?xml version="1.0"?><!----><!---->  <client x="1">') is FileType.PP_XML
    assert sniff(b"\xef\xbb\xbf<!-- x --><client>") is FileType.PP_XML
    many = b"<!---->" * 1170
    assert sniff(many + b"<client>") is FileType.PP_XML  # 8 190 bytes plus the tag
    # Not a Portfolio Performance root
    assert sniff(b"<!-- x --><html><table><tr>") is FileType.HTML_TABLE
    for head in (
        b"<clients>",
        b"<!-- unterminated <client>",
        b"<!-- " + b"x" * 2001 + b"--><client>",
    ):
        with pytest.raises(UnsupportedFile):
            sniff(head)


def test_assistant_number_shape_is_linear_and_capped() -> None:
    cells = [
        "1" + " " * 4094 + "x",
        "1" * 4096 + "x",
        "(" + " " * 4094 + "1",
        "1 " * 2048 + "x",
        "1,2" * 1365 + "?",
    ]
    for cell in cells:
        result, elapsed = _timed(assistant._is_numberish, cell)
        assert result is False
        assert elapsed < LIMIT_SECONDS


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1", True),
        ("-1", True),
        ("+1,5", True),
        ("\u22121.234,56", True),
        ("(1.234,56)", True),
        ("1.234,56-", True),
        ("1 234,56", True),
        ("1'234.5", True),
        ("- 5", True),
        ("1\u00a0234", True),
        ("abc", False),
        ("", False),
        ("1a", False),
        ("-", False),
        ("1" * 64, True),
        ("1" * 65, False),
    ],
)
def test_assistant_number_shape_semantics(text: str, expected: bool) -> None:
    assert assistant._is_numberish(text) is expected
