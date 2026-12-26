"""Criterion 2 on the demo: the assistant rebuilds `demo/profiles/fondos_gestora_csv.yaml`.

The file is the one the generator writes (invented data, generated in a temporary directory).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from app.imports.assistant import ProfileAssistant
from app.imports.extract import file_options
from app.imports.profile import ImportProfile
from app.imports.readers import read_workbook
from app.imports.types import FileType, Limits
from tests.imports.test_assistant import assert_same_import, run

REPO = Path(__file__).resolve().parents[2]
TODAY = date(2026, 12, 20)


def _script(a: ProfileAssistant) -> None:
    a.set_kind("transactions")
    a.set_name("Demo Gestora Inventada - operaciones de fondos (CSV)")
    a.set_description(
        "Operaciones de fondos con traspasos, aportaciones por transferencia y comisiones."
    )
    a.set_match(headers=["Fecha de operación", "Referencia", "Operación", "ISIN", "Importe"])
    a.set_file(encoding="utf-8", delimiter=";")
    a.set_table(header_row=1, order="ascending", skip_footer_rows=1)
    for field, header in (
        ("date", "Fecha de operación"),
        ("value_date", "Fecha valor"),
        ("external_id", "Referencia"),
        ("type", "Operación"),
        ("isin", "ISIN"),
        ("name", "Fondo"),
        ("description", "Concepto"),
        ("units", "Participaciones"),
        ("price", "Valor liquidativo"),
        ("amount", "Importe"),
        ("currency", "Divisa"),
    ):
        a.map_column(field, header=header)
    a.set_formats(date=["%d/%m/%Y"], decimal=",", thousands=".")
    a.set_amount("by_type")
    a.set_units("by_type")
    for text, kind in (
        ("SUSCRIPCION", "buy"),
        ("REEMBOLSO", "sell"),
        ("TRASPASO SALIDA", "transfer_out"),
        ("TRASPASO ENTRADA", "transfer_in"),
        ("TRANSFERENCIA RECIBIDA", "transfer_in"),
        ("COMISION", "fee"),
    ):
        a.add_type_rule("equals", text, kind)  # type: ignore[arg-type]
    a.set_dedupe(["external_id"])
    a.set_transfers(pair_by="amount", max_days=0)


def test_the_assistant_rebuilds_a_demo_profile_on_its_demo_file(tmp_path: Path) -> None:
    from tests.integration.demo_ledger import generate

    generate(tmp_path / "demo", 42)
    data = next((tmp_path / "demo").rglob("fondos_gestora_operaciones.csv")).read_bytes()
    text = (REPO / "demo" / "profiles" / "fondos_gestora_csv.yaml").read_text("utf-8")
    example = ImportProfile.from_yaml(text)
    wb = read_workbook(data, FileType.CSV, file_options(example), Limits())

    assistant = ProfileAssistant(wb, today=TODAY)
    _script(assistant)
    built = assistant.build()

    assert built.yaml == example.to_yaml()  # the same canonical YAML ...
    assert built.sha256 == example.sha256()
    assert_same_import(built.profile, example, wb)  # ... and the same import
    batch, _stats = run(built.profile, wb)
    assert len(batch.rows) > 10 and batch.errors == []
