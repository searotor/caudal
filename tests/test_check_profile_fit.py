"""scripts/check_profile_fit.py prints only verdicts, counts and codes (task 15)."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location(
    "check_profile_fit", ROOT / "scripts" / "check_profile_fit.py"
)
assert spec is not None
assert spec.loader is not None
mod = importlib.util.module_from_spec(spec)
sys.modules["check_profile_fit"] = mod
spec.loader.exec_module(mod)


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("demo")
    subprocess.run(  # noqa: S603
        [sys.executable, str(ROOT / "demo" / "generate.py"), "--out", str(out)],
        check=True,
        capture_output=True,
    )
    return out


def test_a_matching_file_fits(demo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    profile = ROOT / "demo" / "profiles" / "cuenta_bancaria_csv.yaml"
    assert mod.main([str(profile), str(demo / "banco_cuenta_corriente.csv")]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[-1] == "CABE"
    text = (demo / "banco_cuenta_corriente.csv").read_bytes().decode("iso-8859-1")
    for line in text.splitlines()[8:20]:  # no cell of the file reaches the output
        for cell in line.split(";"):
            if len(cell.strip()) > 3:
                assert cell.strip() not in out


def test_a_wrong_file_does_not_fit(demo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    profile = ROOT / "demo" / "profiles" / "fondos_gestora_csv.yaml"
    assert mod.main([str(profile), str(demo / "banco_cuenta_corriente.csv")]) == 1
    assert "NO CABE" in capsys.readouterr().out


def test_an_invalid_profile_reports_code_and_key(
    tmp_path: Path, demo: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bad = tmp_path / "p.yaml"
    bad.write_text("schema: 1\nname: x\nkind: cash\nfile: {type: csv}\nbogus: 1\n")
    assert mod.main([str(bad), str(demo / "banco_cuenta_corriente.csv")]) == 1
    assert "perfil no válido" in capsys.readouterr().out


def test_shape_hides_the_content() -> None:
    from decimal import Decimal

    assert mod.shape("-1.234,56 €") == "texto «-9.999,99 €»"
    assert mod.shape("Ab 12") == "texto «aa 99»"
    assert mod.shape(Decimal("1.5")) == "<Decimal>"
    assert mod.shape(None) == "<vacía>"
    assert mod.shape("9" * 40).endswith("…»")
