"""Check locally whether a real file fits the profile schema v1 (SPEC 14, task 15).

    uv run python scripts/check_profile_fit.py private/my_profile.yaml private/my_file.csv

Run it on your own machine only. It reads the profile you wrote and the file it describes,
runs the same validation, reader, extraction and interpretation as the importer (nothing is
written to the database and nothing goes over the network) and prints **only** a verdict,
counts and error codes with their profile key: never cell contents, headers, names, amounts or
the type texts of the file. Paste just that verdict when you report «cabe» / «no cabe».

Exit code: 0 = fits, 1 = does not fit (profile or rows), 2 = usage error.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.imports.batch import parse_records  # noqa: E402
from app.imports.extract import TableExtractor, file_options  # noqa: E402
from app.imports.profile import ImportProfile  # noqa: E402
from app.imports.readers import read_workbook, sniff  # noqa: E402
from app.imports.types import (  # noqa: E402
    CellValue,
    ImportError_,
    Limits,
    ProfileError,
    RawRecord,
    RowIssue,
)

_SHAPE_MAX = 24


def shape(value: CellValue) -> str:
    """The form of a cell without its content: digits -> 9, letters -> a, rest kept."""
    if value is None:
        return "<vacía>"
    if not isinstance(value, str):
        return f"<{type(value).__name__}>"
    out = "".join("9" if ch.isdigit() else "a" if ch.isalpha() else ch for ch in value)
    return f"texto «{out[:_SHAPE_MAX]}{'…' if len(out) > _SHAPE_MAX else ''}»"


def _out(line: str) -> None:
    sys.stdout.write(line + "\n")


def check(profile_path: Path, file_path: Path, *, shapes: bool = False) -> int:
    try:
        profile = ImportProfile.from_yaml(profile_path.read_bytes())
    except ProfileError as exc:
        _out(f"NO CABE (perfil no válido): {exc.code} en {exc.path or '-'}")
        _out("Revisa esa clave del perfil con docs/IMPORT_PROFILES.md §17 y §20.")
        return 1

    data = file_path.read_bytes()
    try:
        detected = sniff(data[:8192])
    except ImportError_ as exc:
        _out(f"NO CABE (tipo de fichero no reconocido): {exc.code}")
        return 1
    if detected.value != profile.file.type:
        _out(f"NO CABE: el fichero es {detected.value} y el perfil dice {profile.file.type}")
        return 1

    try:
        wb = read_workbook(data, detected, file_options(profile), Limits())
        items: list[RawRecord | RowIssue] = list(TableExtractor().extract(wb, profile))
        batch = parse_records(items, profile)
    except ImportError_ as exc:
        _out(f"NO CABE (estructura): {exc.code} ({exc.detail or '-'})")
        return 1

    kinds = Counter(type(row).__name__ for row in batch.rows)
    errors = Counter((i.code, i.field or "-") for i in batch.errors)
    warnings = Counter(i.code for i in batch.issues if i.severity == "warning")
    _out(f"Perfil: válido (kind {profile.kind}, fichero {detected.value})")
    _out(
        f"Filas interpretadas: {len(batch.rows)} "
        + ", ".join(f"{k}={v}" for k, v in sorted(kinds.items()))
    )
    _out(f"Filas ignoradas por tipo: {len(batch.ignored)}")
    _out(f"Textos de tipo sin regla: {len(set(batch.unknown_type_texts))} distintos")
    for code, count in sorted(warnings.items()):
        _out(f"Aviso {code}: {count}")
    if not errors and batch.rows:
        _out("CABE")
        return 0
    if not errors:
        _out("NO CABE: ninguna fila de datos (revisa table, header y end)")
        return 1
    _out("NO CABE: errores por fila (código, campo del perfil, filas):")
    for (code, field), count in sorted(errors.items()):
        _out(f"  {code} {field}: {count}")
    if shapes:
        records = {(r.ref.sheet, r.ref.row): r for r in items if isinstance(r, RawRecord)}
        _out("Forma de las celdas con error (9 = dígito, a = letra; sin el contenido):")
        seen: Counter[tuple[str, str, str]] = Counter()
        for issue in batch.errors:
            record = records.get((issue.ref.sheet, issue.ref.row))
            if record is None or issue.field is None:
                continue
            seen[(issue.code, issue.field, shape(record.fields.get(issue.field)))] += 1
        for (code, field, form), count in sorted(seen.items()):
            _out(f"  {code} {field}: {form} ({count})")
    _out("Si un error solo se arregla con una capacidad que el esquema no tiene, informa")
    _out("«no cabe: falta X» describiendo la capacidad, sin datos del fichero.")
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("profile", type=Path, help="profile YAML (keep it in private/)")
    parser.add_argument("file", type=Path, help="real file it describes (keep it in private/)")
    parser.add_argument(
        "--formas",
        action="store_true",
        help="show the form of each failing cell (digits as 9, letters as a), never its content",
    )
    args = parser.parse_args(argv)
    for path in (args.profile, args.file):
        if not path.is_file():
            _out(f"No existe el fichero: {path.name}")
            return 2
    return check(args.profile, args.file, shapes=args.formas)


if __name__ == "__main__":
    raise SystemExit(main())
