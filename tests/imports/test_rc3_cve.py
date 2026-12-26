"""Regressions of the public vulnerability review of 1.0.0rc3. Invented data only."""

from __future__ import annotations

import gzip
import io
import logging
import zipfile
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from app.imports.readers import read_workbook
from app.imports.types import FileOptions, FileType, Limits, UnsupportedFile
from app.mqtt.supervisor import MAX_RESPONSE_BYTES, SupervisorClient
from tests.imports.builders import inline, make_xlsx, row, sheet_xml

ROOT = Path(__file__).resolve().parents[2]
# no entity and no external reference: only the DTD itself (expat CVEs on attribute lists)
DTD = b'<!DOCTYPE a [<!ATTLIST b c CDATA "d">]>'


def _with_dtd(part: str) -> bytes:
    data = make_xlsx({"S": sheet_xml(row(1, inline("A1", "x")))}, shared=["x"])
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as src, zipfile.ZipFile(out, "w") as dst:
        for info in src.infolist():
            raw = src.read(info)
            if info.filename == part:
                at = raw.index(b"?>") + 2 if raw.startswith(b"<?xml") else 0
                raw = raw[:at] + DTD + raw[at:]
            dst.writestr(info, raw)
    return out.getvalue()


@pytest.mark.parametrize(
    "part",
    [
        "xl/workbook.xml",
        "xl/_rels/workbook.xml.rels",
        "xl/sharedStrings.xml",
        "xl/worksheets/sheet1.xml",
    ],
)
def test_an_xlsx_part_with_a_doctype_is_refused(part: str) -> None:
    with pytest.raises(UnsupportedFile) as info:
        read_workbook(_with_dtd(part), FileType.XLSX, FileOptions(), Limits())
    assert (info.value.code, info.value.detail) == ("E_FILE_TYPE", "xml")


class _Stream(httpx.AsyncByteStream):
    def __init__(self, chunks: list[bytes]) -> None:
        self.chunks = chunks
        self.read = 0

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for chunk in self.chunks:
            self.read += 1
            yield chunk


def _ask(response: httpx.Response, monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    monkeypatch.setenv("SUPERVISOR_TOKEN", "token-value")
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return response

    assert SupervisorClient(httpx.MockTransport(handler)).mqtt_credentials() is None
    return seen


@pytest.mark.parametrize("encoding", ["gzip", "deflate", "br", "gzip, gzip"])
def test_the_supervisor_query_never_inflates_an_answer(
    encoding: str, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    stream = _Stream([gzip.compress(b"{}")])
    answer = httpx.Response(200, headers={"Content-Encoding": encoding}, stream=stream)
    with caplog.at_level(logging.WARNING):
        seen = _ask(answer, monkeypatch)
    assert seen[0].headers["Accept-Encoding"] == "identity"
    assert stream.read == 0
    assert "MQTT_SUPERVISOR_E_INVALID" in caplog.text


def test_the_supervisor_answer_is_cut_at_the_cap(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    stream = _Stream([b" " * 4096] * 100)
    with caplog.at_level(logging.WARNING):
        _ask(httpx.Response(200, stream=stream), monkeypatch)
    assert stream.read <= MAX_RESPONSE_BYTES // 4096 + 1
    assert "MQTT_SUPERVISOR_E_TOO_LARGE" in caplog.text


def test_the_docs_ask_for_an_updated_home_assistant_and_own_backups() -> None:
    for path, words in (
        ("docs/user/en/15-privacy-security.md", ("2026.7.0", "CAUDAL_TRUSTED_PROXIES")),
        ("docs/user/es/15-privacy-security.md", ("2026.7.0", "CAUDAL_TRUSTED_PROXIES")),
        ("addon/DOCS.md", ("2026.7.0", "backups you made yourself", "copias que hayas hecho tú")),
    ):
        text = " ".join((ROOT / path).read_text().replace("\n> ", " ").split())
        for expected in words:
            assert expected in text, path
