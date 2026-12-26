"""An invented current-account statement for the "File" tab tests: the head of the demo file with
new references, one impossible date and hostile texts in the description."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

HOSTILE = ("=SUMA(A1:A3)", '=HYPERLINK("x")', "+1", "@x", "-x", "<script>alert(1)</script>")
GOOD_DATE = "05.01.2021"
BAD_DATE = "32.01.2021"


def statement(demo_dir: Path, tag: str) -> bytes:
    raw = (demo_dir / "banco_cuenta_corriente.csv").read_text(encoding="iso-8859-1")
    out: list[str] = []
    rows = 0
    for line in raw.splitlines():
        cols = line.split(";")
        if len(cols) >= 9 and re.fullmatch(r"\d\d\.\d\d\.\d{4}", cols[0]):
            if rows == len(HOSTILE):
                break
            cols[2] = tag + cols[2]
            cols[4] = HOSTILE[rows]
            if rows == 1:
                cols[0] = BAD_DATE
            rows += 1
        out.append(";".join(cols))
    return "\n".join(out).encode("iso-8859-1")


def upload(harness: Any, demo_dir: Path, tag: str) -> int:
    from sqlalchemy import select

    from app.db import models as m

    with harness.services.factory() as session:
        profile = next(
            p.id for p in session.scalars(select(m.ImportProfile)) if "cuenta corriente" in p.name
        )
    response = harness.call(
        "admin",
        "POST",
        "/import/upload",
        data={"profile_id": str(profile)},
        files={"file": ("grid.csv", statement(demo_dir, tag), "text/csv")},
        headers={"Accept": "application/json"},
    )
    assert response.status_code == 200, response.text
    return int(response.json()["batch_id"])
