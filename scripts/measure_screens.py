"""Time every screen of the menu with the invented ten-year household (`demo/large.py`).

    uv run python scripts/measure_screens.py [--workers 4] [--json FILE]

One Markdown row per address: seconds of the first visit after a write of data (`cold`: every
cache in memory is empty; the stored daily values are filled, as after the nightly job), median of
three more visits (`warm`), SQL statements of each and size of the answer. `short` is the
statements of the first visit with a household of four years, and `same` the times that the most
repeated statement ran: a much smaller `short` or a high `same` mean that they grow with the rows.
An address is slow over 1 s warm or 3 s cold. The times compare only with others of the same
machine and the same number of workers. Takes about a minute.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import date
from multiprocessing import get_context
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from sqlalchemy import event, update  # noqa: E402 - after the path of the repository

from app.db import models as m  # noqa: E402
from tests.golden import figures, households  # noqa: E402

SLOW_WARM, SLOW_COLD = 1.0, 3.0
GROWTH = 1.5  # times more statements than with the short household
REPEATED = 8  # times the same statement in one visit: once per account, line or month
REPEATS = 3
SIZES: dict[str, dict[str, int]] = {"long": {}, "short": {"years": 4, "movements": 16_000}}
Row = dict[str, Any]


def _measure(
    database: str, root: str, today: date, part: int, parts: int, short: bool
) -> list[Row]:
    rows: list[Row] = []
    ran: Counter[str] = Counter()
    with figures.application(Path(database), Path(root), today) as app:
        services = app.services

        def counted(_c: Any, _k: Any, statement: str, *_rest: Any) -> None:
            if not statement.startswith(("BEGIN", "PRAGMA")):
                ran[statement] += 1

        event.listen(services.engine, "before_cursor_execute", counted)

        def visit(url: str) -> tuple[float, int, int, int]:
            kind = "application/json" if ".json" in url else "text/html"
            ran.clear()
            start = time.perf_counter()
            answer = app.get(url, kind)
            took = time.perf_counter() - start
            if answer.status_code != 200:
                raise RuntimeError(f"{url}: {answer.status_code}")
            return took, ran.total(), max(ran.values()), len(answer.content)

        for url in figures.screens(services, today)[part::parts]:
            with services.factory.begin() as s:  # any write of data empties the caches
                s.execute(update(m.Holder).values(display_name=m.Holder.display_name))
            services.data_changed()
            cold, cold_sql, repeated, size = visit(url)
            row: Row = {
                "url": url, "cold": cold, "cold_sql": cold_sql, "repeated": repeated, "size": size,
            }  # fmt: skip
            if not short:
                again = [visit(url) for _ in range(REPEATS)]
                row["warm"] = statistics.median(x[0] for x in again)
                row["warm_sql"] = again[-1][1]
            rows.append(row)
    return rows


def _make(database: str, root: str, size: dict[str, int]) -> tuple[float, date]:
    """Write the household and fill its daily values; the seconds this takes and the last day."""
    document, today = households.large_document(**size)
    households.write_database(document, Path(database), today)
    with figures.application(Path(database), Path(root), today) as app:
        start = time.perf_counter()
        app.services.summary.refresh_daily_cache()
        return time.perf_counter() - start, today


def measure(workers: int) -> tuple[list[Row], float]:
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        found: dict[str, list[Row]] = {}
        with ProcessPoolExecutor(workers, mp_context=get_context("spawn")) as pool:
            made = {
                name: pool.submit(_make, str(root / f"{name}.db"), str(root / name), size)
                for name, size in SIZES.items()
            }
            filling, today = made["long"].result()
            made["short"].result()
            for name in ("long", "short"):
                database = str(root / name / "caudal.db")
                jobs = [
                    pool.submit(
                        _measure, database, str(root / f"{name}-{n}"), today, n, workers,
                        name == "short",
                    )
                    for n in range(workers)
                ]  # fmt: skip
                found[name] = [row for job in jobs for row in job.result()]
    # the ids in the addresses are not the same in both: the order of the list is
    for long, short in zip(found["long"], found["short"], strict=True):
        long["short_sql"] = short["cold_sql"]
    return sorted(found["long"], key=lambda r: -r["cold"]), filling


def remarks(row: Row) -> str:
    notes = []
    if row["warm"] > SLOW_WARM or row["cold"] > SLOW_COLD:
        notes.append("slow")
    if row["cold_sql"] > GROWTH * row["short_sql"]:
        notes.append("grows")
    if row["repeated"] >= REPEATED:
        notes.append("repeats")
    return ", ".join(notes)


def main() -> int:
    parser = argparse.ArgumentParser(description="Time every screen with an invented household.")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--json", type=Path, help="also write the rows to this file")
    options = parser.parse_args()
    start = time.perf_counter()
    rows, filling = measure(options.workers)
    out = [
        "| Screen | cold s | warm s | SQL cold | SQL warm | SQL short | same | KB | |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    out += [
        f"| `{r['url']}` | {r['cold']:.2f} | {r['warm']:.3f} | {r['cold_sql']} | {r['warm_sql']} "
        f"| {r['short_sql']} | {r['repeated']} | {r['size'] / 1024:.0f} | {remarks(r)} |"
        for r in rows
    ]
    sys.stdout.write("\n".join(out) + f"\n\nFirst filling of the daily values: {filling:.1f} s\n")
    sys.stdout.write(f"{time.perf_counter() - start:.0f} s\n")
    if options.json is not None:
        options.json.write_text(json.dumps(rows, indent=1), "utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
