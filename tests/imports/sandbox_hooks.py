"""Reader replacements for sandbox tests (loaded in the child via ``reader_factory``)."""

from __future__ import annotations

import os
import time

from app.imports.types import FileOptions, FileType, Limits, Sheet, Workbook


def hang(data: bytes, options: FileOptions, limits: Limits) -> Workbook:
    while True:
        time.sleep(0.05)


def spin(data: bytes, options: FileOptions, limits: Limits) -> Workbook:
    while True:
        pass


def sleep_briefly(data: bytes, options: FileOptions, limits: Limits) -> Workbook:
    time.sleep(1.5)
    return Workbook(FileType.CSV, (Sheet("s", (("done",),)),))


def env_names(data: bytes, options: FileOptions, limits: Limits) -> Workbook:
    rows = tuple((name,) for name in sorted(os.environ))
    return Workbook(FileType.CSV, (Sheet("env", rows),))


def hog(data: bytes, options: FileOptions, limits: Limits) -> Workbook:
    blocks = []
    while True:
        blocks.append(bytearray(64 * 2**20))


def crash(data: bytes, options: FileOptions, limits: Limits) -> Workbook:
    os._exit(7)


def raise_secret(data: bytes, options: FileOptions, limits: Limits) -> Workbook:
    raise RuntimeError("cell content 1234.56 must never travel")


def bad_cell(data: bytes, options: FileOptions, limits: Limits) -> Workbook:
    return Workbook(FileType.CSV, (Sheet("s", ((object(),),)),))  # type: ignore[arg-type]
