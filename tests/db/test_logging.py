from __future__ import annotations

import io
import json
import logging
from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, insert
from sqlalchemy.exc import IntegrityError

from app.db import models as m
from app.logging import (
    JsonFormatter,
    configure_logging,
    correlation_id,
    log_event,
    new_correlation_id,
)


@pytest.fixture
def stream() -> Iterator[io.StringIO]:
    buf = io.StringIO()
    handler = logging.StreamHandler(buf)
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("caudal.test")
    logger.handlers[:] = [handler]
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    yield buf
    logger.handlers.clear()
    correlation_id.set(None)


def lines(buf: io.StringIO) -> list[dict[str, object]]:
    return [json.loads(x) for x in buf.getvalue().splitlines()]


def test_structure_and_correlation(stream: io.StringIO) -> None:
    cid = new_correlation_id()
    log_event(logging.getLogger("caudal.test"), logging.INFO, "IMPORT_DONE", rows=10, ms=1.5)
    (line,) = lines(stream)
    assert line["code"] == "IMPORT_DONE"
    assert line["cid"] == cid
    assert line["level"] == "INFO"
    assert str(line["ts"]).endswith("Z")
    assert line["fields"] == {"rows": 10, "ms": 1.5}


def test_free_text_and_sensitive_strings_are_never_emitted(stream: io.StringIO) -> None:
    log = logging.getLogger("caudal.test")
    log.info("Loaded fund %s with 1234.56", "QZ0000000006")
    log.info("free text: Alice Smith 1234.56")
    log_event(log, logging.INFO, "OK", isin="QZ0000000006", name="Fund A", amount=None)
    out = stream.getvalue()
    for secret in ("QZ0000000006", "Alice", "1234.56", "Fund A"):
        assert secret not in out
    got = lines(stream)
    assert got[0]["code"] == "LOG_UNSTRUCTURED"
    assert got[1]["code"] == "LOG_UNSTRUCTURED"
    assert got[2]["fields"] == {"isin": "[redacted]", "name": "[redacted]", "amount": None}


def test_traceback_has_no_locals_nor_message(stream: io.StringIO) -> None:
    log = logging.getLogger("caudal.test")
    try:
        secret_local = "SENTINEL-LOCAL"  # noqa: F841
        raise ValueError("SENTINEL-MESSAGE")
    except ValueError:
        log.exception("E_BOOM")
    out = stream.getvalue()
    assert "SENTINEL" not in out
    (line,) = lines(stream)
    assert line["exc_type"] == "ValueError"
    assert any("test_logging.py" in f for f in line["frames"])  # type: ignore[attr-defined]


def test_configure_logging_writes_json_to_stdout(capsys: pytest.CaptureFixture[str]) -> None:
    root = logging.getLogger()
    saved, level = root.handlers[:], root.level
    try:
        configure_logging()
        logging.getLogger("caudal.x").warning("W_SOMETHING")
        out = capsys.readouterr().out
        assert json.loads(out)["code"] == "W_SOMETHING"
    finally:
        root.handlers[:] = saved
        root.setLevel(level)


def test_sqlalchemy_errors_hide_bound_values(engine: Engine) -> None:
    """LCE-I1: a constraint error must not carry the bound values in its message."""
    sentinel = "SENTINELZQX invented name"
    with pytest.raises(IntegrityError) as caught, engine.begin() as conn:
        conn.execute(insert(m.Institution), [{"name": sentinel}, {"name": sentinel}])
    assert sentinel not in str(caught.value)
