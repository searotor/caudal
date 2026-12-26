"""CI of the community catalog (criterion 15) with invented folders created in ``tmp_path``."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from app.imports.catalog_ci import (
    Finding,
    _HtmlText,
    check_catalog,
    check_folder,
    has_loose_quote,
    has_yaml_comment,
    is_formula_cell,
)
from app.imports.sample_spec import SampleSpecError, parse_sample_spec
from scripts.check_community_profiles import build_binary, main
from tests.imports import catalog_fixtures as fx


def codes(findings: list[Finding]) -> set[str]:
    return {f.code for f in findings}


def run(root: Path) -> list[Finding]:
    return check_catalog(root, writer=build_binary)


# --------------------------------------------------------------------------- accepted


def test_valid_folders_are_accepted(tmp_path: Path) -> None:
    fx.write_a(tmp_path)
    fx.write_b(tmp_path)
    assert run(tmp_path) == []


def test_xls_sample_is_built_in_memory(tmp_path: Path) -> None:
    sample = fx.SAMPLE_B.replace("@type xlsx", "@type xls")
    profile = fx.PROFILE_B.replace("type: xlsx", "type: xls")
    fx.write_folder(
        tmp_path,
        "es/bank-b/holdings",
        profile=profile,
        sample=sample,
        sample_name="sample.txt",
        expected=fx.EXPECTED_B,
    )
    assert run(tmp_path) == []


def test_root_files_are_allowed(tmp_path: Path) -> None:
    fx.write_a(tmp_path)
    (tmp_path / "README.md").write_text("x", encoding="utf-8")
    (tmp_path / ".gitkeep").write_text("", encoding="utf-8")
    assert run(tmp_path) == []


def test_empty_catalog_is_accepted(tmp_path: Path) -> None:
    assert run(tmp_path) == []


# --------------------------------------------------------------------------- rejected


def mutate(path: Path, name: str, fn: Callable[[str], str]) -> None:
    file = path / name
    file.write_text(fn(file.read_text(encoding="utf-8")), encoding="utf-8")


@pytest.mark.parametrize(
    "cell",
    [
        "=1+1",
        "@SUM(1)",
        "+cmd|x",
        "-2+3",
        "-A1",
        "\tx",
        "\rx",
        " =1",
        "a;=1",
        "a,@x",
        "--1",
        '"=1+1"',
        "'=1+1'",
        '""=1+1',
        '" =1"',
        'a;"@x"',
        '"-2+3"',
        "a|=1",
        "a\n=1",
        "\u2003=1",
        "\u3000=1",
    ],
)
def test_formula_like_cells(cell: str) -> None:
    assert is_formula_cell(cell)


@pytest.mark.parametrize(
    "cell",
    ['-1,2*HYPERLINK("x")', "+1|A1", "-|A1", "-1\n*A1", "+1\n*cmd|'/c calc'!A0", "\uff1d1+1",
     "\uff0b1*A1", "\uff201", "a;-1|A1", "a;-1\n*A1", "a;+1\n*cmd|'/c calc'!A0", "a;-1,2*A1"],
)  # fmt: skip
def test_a_figure_or_a_wide_sign_does_not_hide_a_formula(cell: str) -> None:
    assert is_formula_cell(cell)


def test_a_loose_double_quote_can_join_cells_only_with_another_quote() -> None:
    for quote in ("'", "none"):
        for cell in ('"-1', 'x";"-1', '"', '"a""b"', '5" pipe'):
            assert has_loose_quote(cell, quote), cell
        assert not has_loose_quote('"Memo"', quote) and not has_loose_quote("Memo", quote)
    assert not has_loose_quote('5" pipe', '"') and not has_loose_quote('5" pipe', None)


@pytest.mark.parametrize(
    "cell",
    ["-25,50", "+1.234,56", "-1 234.5", "-25,50 €", "-€ 3", "25,50-", "(3,00)", "-", "-.5",
     "+100 EUR", "Cargo/Abono", "a - b", "x@example", "IVA; -0,42", "",
     '"Memo"', "L'Oreal", '"-25,50"', '"-"', "a|b"],
)  # fmt: skip
def test_plain_text_and_signed_figures_are_not_formulas(cell: str) -> None:
    assert not is_formula_cell(cell)


@pytest.mark.parametrize(
    "extra",
    ['A-9;2025-03-06;=HYPERLINK("x");-1,00;EUR', 'A-9;2025-03-06;"@SUM(1)";-1,00;EUR',
     "A-9;2025-03-06;memo,=1+1;-1,00;EUR", "A-9;2025-03-06;\tmemo;-1,00;EUR"],
)  # fmt: skip
def test_a_formula_in_a_csv_sample_is_rejected(extra: str, tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    mutate(folder, "sample.csv", lambda t: t + extra + "\n")
    assert "E_COM_SAMPLE_FORMULA" in codes(run(tmp_path))


@pytest.mark.parametrize("cell", ["=1+1", "s:@SUM(1)", "-x"])
def test_a_formula_in_a_spec_sample_is_rejected(cell: str, tmp_path: Path) -> None:
    folder = fx.write_b(tmp_path)
    mutate(folder, "sample.txt", lambda t: t.replace("Invented Fund Two", cell))
    assert "E_COM_SAMPLE_FORMULA" in codes(run(tmp_path))


@pytest.mark.parametrize(
    ("cells", "refused"),
    [
        ("<td>-1<i>*cmd|'/c calc'!A0</i></td>", True),
        ('<td>-1<!-- x -->*HYPERLINK("x")</td>', True),
        ("<td>-<b>1+A1</b></td>", True),
        ("<td>-1</td>\n<td>*A1</td>", False),
        ("<td>a<br><b>-</b>1*A1</td>", True),  # a line of a cell may become a cell
        ("<td>a<p><i>-</i>1*A1</p></td>", True),
        ("<td><b>-25,50</b> EUR</td><td>Memo</td>", False),
    ],
)
def test_the_whole_html_cell_is_checked(cells: str, refused: bool) -> None:
    parser = _HtmlText()
    parser.feed(f"<table><tr>{cells}</tr></table>")
    parser.close()
    assert any(is_formula_cell(text) for _, text in parser.chunks) is refused


@pytest.mark.parametrize("cell", ["<td>=1+1</td>", "<td><b></b>&#64;x</td>", "<p>+a</p>"])
def test_a_formula_in_an_html_sample_is_rejected(cell: str, tmp_path: Path) -> None:
    folder = tmp_path / "es" / "bank-h" / "ledger"
    folder.mkdir(parents=True)
    (folder / "sample.html").write_text(f"<table><tr>\n\t{cell}</tr></table>\n", "utf-8")
    (folder / "meta.yaml").write_text(fx.META, "utf-8")
    found = check_folder(folder, "es/bank-h/ledger").findings
    assert "E_COM_SAMPLE_FORMULA" in codes(found)


def _html_markup(cell: str, tmp_path: Path, start: str = "") -> bool:
    folder = tmp_path / "es" / "bank-h" / "ledger"
    folder.mkdir(parents=True)
    text = f"{start}<table><tr>\n{cell}</tr></table>\n"
    (folder / "sample.html").write_text(text, "utf-8")
    (folder / "meta.yaml").write_text(fx.META, "utf-8")
    return "E_COM_SAMPLE_HTML" in codes(check_folder(folder, "es/bank-h/ledger").findings)


@pytest.mark.parametrize(
    "cell",
    [
        "<script>x</script>", "<td onclick='x'>a</td>", "<td style='display:none'>a</td>",
        "<a href='https://example.org'>a</a>", "<img src=x>", "<!-- hidden -->", "<td>a</td><!x>",
        "<?php x ?>", "<![CDATA[x]]>", "<td>a&#8203;b</td>", "<td>a&#x202e;b</td>", "<td>&#0;</td>",
        "<td colspan='2;x'>a</td>", "<svg></svg>", "<iframe></iframe>", "<title>x</title>",
        "<td>&#0;=1+1</td>", "<meta charset='utf-7'><td>a</td>", "<td charset='utf-8'>a</td>",
        "<td colspan='x'>a</td>", "<td>a</td onclick=x hidden>", "<td>a&#1;</td>",
        "<td>a&#99999999999;</td>",
    ],
)  # fmt: skip
def test_an_html_sample_is_only_a_plain_table(cell: str, tmp_path: Path) -> None:
    assert _html_markup(cell, tmp_path)


@pytest.mark.parametrize("end", ["<img src=x onerror=x", '<img alt="> onerror=x', "<b"])
def test_an_html_sample_does_not_end_in_an_open_tag(end: str, tmp_path: Path) -> None:
    folder = tmp_path / "es" / "bank-h" / "ledger"
    folder.mkdir(parents=True)
    text = "<table><tr><td>a</td></tr></table>" + end
    (folder / "sample.html").write_text(text, "utf-8")
    (folder / "meta.yaml").write_text(fx.META, "utf-8")
    assert "E_COM_SAMPLE_HTML" in codes(check_folder(folder, "es/bank-h/ledger").findings)


def test_the_html_that_banks_and_caudal_write_is_a_plain_table(tmp_path: Path) -> None:
    start = '<!DOCTYPE html>\n<html><head><meta charset="utf-8"></head><body><p>Movements</p>'
    cell = '<td colspan="2"><b>Memo</b> <i>x</i><br><span>a&nbsp;&amp; b</span></td>'
    assert not _html_markup(cell, tmp_path, start)


def test_profile_with_iban_is_rejected(tmp_path: Path) -> None:
    iban = fx.make_iban("ES", "00000000000000000001")
    folder = fx.write_a(tmp_path)
    mutate(folder, "profile.yaml", lambda t: t + f'description: "Account {iban}"\n')
    found = run(tmp_path)
    assert "E_COM_PERSONAL_DATA" in codes(found)
    assert any("description" in f.where and "iban" in f.where for f in found)
    assert iban not in "\n".join(str(f) for f in found)


def test_profile_with_yaml_comment_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    mutate(folder, "profile.yaml", lambda t: t + "# written by somebody\n")
    assert "E_COM_YAML_COMMENT" in codes(run(tmp_path))


def test_meta_with_yaml_comment_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    mutate(folder, "meta.yaml", lambda t: "# hi\n" + t)
    assert "E_COM_YAML_COMMENT" in codes(run(tmp_path))


def test_binary_sample_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    (folder / "sample.csv").write_bytes(b"PK\x03\x04\x00\x00binary")
    assert "E_COM_SAMPLE_BINARY" in codes(run(tmp_path))


def test_xlsx_binary_in_the_folder_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_b(tmp_path)
    (folder / "sample.xlsx").write_bytes(b"PK\x03\x04")
    assert "E_COM_EXTRA_FILE" in codes(run(tmp_path))


def test_sample_over_64_kib_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    (folder / "sample.csv").write_text(fx.SAMPLE_A + "x" * (64 * 1024), encoding="utf-8")
    assert "E_COM_SAMPLE_SIZE" in codes(run(tmp_path))


def test_sample_over_50_rows_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    rows = "".join(f"A-{i};2025-03-03;Invented;1,00;EUR\n" for i in range(60))
    (folder / "sample.csv").write_text(fx.SAMPLE_A.splitlines()[0] + "\n" + rows, encoding="utf-8")
    assert "E_COM_SAMPLE_ROWS" in codes(run(tmp_path))


def test_spec_sample_over_50_rows_is_rejected(tmp_path: Path) -> None:
    rows = "".join(f"Fund {i} | n:1 | n:2 | d:2025-03-14 | EUR\n" for i in range(60))
    head = fx.SAMPLE_B.split("Invented Fund One")[0]
    fx.write_folder(
        tmp_path,
        "es/bank-b/holdings",
        profile=fx.PROFILE_B,
        sample=head + rows,
        sample_name="sample.txt",
        expected=fx.EXPECTED_B,
    )
    assert "E_COM_SAMPLE_ROWS" in codes(run(tmp_path))


def test_html_sample_rows_are_counted_as_tr(tmp_path: Path) -> None:
    rows = "<tr><td>x</td></tr>" * 60
    folder = fx.write_a(tmp_path)
    (folder / "sample.csv").unlink()
    (folder / "sample.html").write_text(f"<table>{rows}</table>", encoding="utf-8")
    assert "E_COM_SAMPLE_ROWS" in codes(run(tmp_path))


def test_isin_without_qz_prefix_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    mutate(folder, "sample.csv", lambda t: t.replace(fx.QZ_ISIN, fx.OTHER_ISIN))
    assert "E_COM_SAMPLE_ISIN" in codes(run(tmp_path))


def test_qz_isin_with_bad_check_digit_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    wrong = fx.QZ_ISIN[:-1] + str((int(fx.QZ_ISIN[-1]) + 1) % 10)
    mutate(folder, "sample.csv", lambda t: t.replace(fx.QZ_ISIN, wrong))
    assert "E_COM_SAMPLE_ISIN" in codes(run(tmp_path))


def test_iban_in_sample_is_rejected(tmp_path: Path) -> None:
    iban = fx.make_iban("ES", "00000000000000000001")
    folder = fx.write_a(tmp_path)
    mutate(folder, "sample.csv", lambda t: t.replace("Invented deposit", iban))
    found = run(tmp_path)
    assert "E_COM_SAMPLE_IBAN" in codes(found)
    assert iban not in "\n".join(str(f) for f in found)


def test_email_in_sample_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    mutate(folder, "sample.csv", lambda t: t.replace("Invented deposit", "me@example.invalid"))
    assert "E_COM_PERSONAL_DATA" in codes(run(tmp_path))


def test_result_different_from_expected_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    expected = json.loads(json.dumps(fx.EXPECTED_A))
    expected["totals"]["EUR"]["withdrawal"]["amount"] = "-35.51"
    (folder / "expected.json").write_text(json.dumps(expected), encoding="utf-8")
    found = run(tmp_path)
    assert codes(found) == {"E_COM_EXPECTED_MISMATCH"}
    assert found[0].where == "totals.EUR.withdrawal"
    assert "35.5" not in str(found[0])


def test_expected_count_mismatch_and_bad_format(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    expected = json.loads(json.dumps(fx.EXPECTED_A))
    expected["counts"]["rows"] = 4
    (folder / "expected.json").write_text(json.dumps(expected), encoding="utf-8")
    assert {f.where for f in run(tmp_path)} == {"counts.rows"}
    (folder / "expected.json").write_text('{"counts": 1.5}', encoding="utf-8")
    assert codes(run(tmp_path)) == {"E_COM_EXPECTED_FORMAT"}


def test_sample_with_import_errors_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    mutate(folder, "sample.csv", lambda t: t.replace("100,00", "abc"))
    found = run(tmp_path)
    assert "E_COM_IMPORT_ERRORS" in codes(found)
    assert "abc" not in "\n".join(str(f) for f in found)


def test_match_with_one_header_and_no_anchor_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    weak = fx.PROFILE_A.replace(
        '["Zorbland ref", "Quuxmove date", "Blargo amount"]', '["Zorbland ref"]'
    )
    (folder / "profile.yaml").write_text(weak, encoding="utf-8")
    assert "E_COM_MATCH_WEAK" in codes(run(tmp_path))


def test_match_with_only_generic_headers_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    weak = fx.PROFILE_A.replace(
        '["Zorbland ref", "Quuxmove date", "Blargo amount"]', '["Date", "Amount", "Memo"]'
    ).replace('"Memo"]', '"Concept"]')
    (folder / "profile.yaml").write_text(weak, encoding="utf-8")
    assert "E_COM_MATCH_WEAK" in codes(run(tmp_path))


def test_profile_without_match_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    lines = [ln for ln in fx.PROFILE_A.splitlines() if "match" not in ln and "headers" not in ln]
    (folder / "profile.yaml").write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert "E_COM_MATCH_WEAK" in codes(run(tmp_path))


def test_anchor_cell_makes_match_specific(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    anchored = fx.PROFILE_A.replace(
        'headers: ["Zorbland ref", "Quuxmove date", "Blargo amount"]',
        'cells: [{row: 1, column: 1, equals: "Zorbland ref"}]',
    )
    (folder / "profile.yaml").write_text(anchored, encoding="utf-8")
    assert run(tmp_path) == []


def test_generic_anchor_cell_is_not_enough(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    anchored = fx.PROFILE_A.replace(
        'headers: ["Zorbland ref", "Quuxmove date", "Blargo amount"]',
        'cells: [{row: 1, column: 4, equals: "Blargo amount"}, {row: 1, column: 5, equals: "Ccy"}]',
    )
    (folder / "profile.yaml").write_text(anchored, encoding="utf-8")
    # "Blargo amount" is not a generic header, so this one is accepted; "Ccy" alone would not be.
    assert run(tmp_path) == []
    alone = fx.PROFILE_A.replace(
        'headers: ["Zorbland ref", "Quuxmove date", "Blargo amount"]',
        'cells: [{row: 1, column: 5, equals: "Ccy"}]',
    )
    (folder / "profile.yaml").write_text(alone, encoding="utf-8")
    assert "E_COM_MATCH_WEAK" in codes(run(tmp_path))


def test_profile_proposed_for_another_profiles_sample_is_rejected(tmp_path: Path) -> None:
    fx.write_a(tmp_path)
    other = fx.PROFILE_A.replace("Invented Bank A - ledger", "Invented Bank C - ledger")
    fx.write_folder(
        tmp_path,
        "es/bank-c/ledger",
        profile=other,
        sample=fx.SAMPLE_A,
        sample_name="sample.csv",
        expected=fx.EXPECTED_A,
    )
    found = run(tmp_path)
    assert "E_COM_CROSS_MATCH" in codes(found)
    assert {f.ref for f in found if f.code == "E_COM_CROSS_MATCH"} == {
        "es/bank-a/ledger",
        "es/bank-c/ledger",
    }


def test_cross_check_with_only_one_target_still_uses_the_whole_catalog(tmp_path: Path) -> None:
    fx.write_a(tmp_path)
    other = fx.PROFILE_A.replace("Invented Bank A - ledger", "Invented Bank C - ledger")
    new = fx.write_folder(
        tmp_path,
        "es/bank-c/ledger",
        profile=other,
        sample=fx.SAMPLE_A,
        sample_name="sample.csv",
        expected=fx.EXPECTED_A,
    )
    found = check_catalog(tmp_path, [new], build_binary)
    assert {f.ref for f in found} == {"es/bank-c/ledger"}
    assert "E_COM_CROSS_MATCH" in codes(found)


def test_duplicate_profile_names_are_rejected(tmp_path: Path) -> None:
    fx.write_a(tmp_path)
    b = fx.PROFILE_B.replace("Invented Bank B - holdings", "Invented Bank A - ledger")
    fx.write_folder(
        tmp_path,
        "es/bank-b/holdings",
        profile=b,
        sample=fx.SAMPLE_B,
        sample_name="sample.txt",
        expected=fx.EXPECTED_B,
    )
    assert "E_COM_NAME_DUPLICATE" in codes(run(tmp_path))


def test_extra_files_in_the_folder_are_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    (folder / "notes.txt").write_text("hello", encoding="utf-8")
    assert "E_COM_EXTRA_FILE" in codes(run(tmp_path))


def test_second_sample_and_subfolder_are_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    (folder / "sample.html").write_text("<table></table>", encoding="utf-8")
    assert "E_COM_EXTRA_FILE" in codes(run(tmp_path))
    (folder / "sample.html").unlink()
    (folder / "sub").mkdir()
    assert "E_COM_EXTRA_FILE" in codes(run(tmp_path))


def test_symlink_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    target = tmp_path / "elsewhere.txt"
    target.write_text("x", encoding="utf-8")
    (folder / "link.txt").symlink_to(target)
    assert "E_COM_EXTRA_FILE" in codes(run(tmp_path))


def test_missing_files_are_reported(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    (folder / "expected.json").unlink()
    (folder / "meta.yaml").unlink()
    found = run(tmp_path)
    assert {f.where for f in found if f.code == "E_COM_MISSING_FILE"} == {
        "expected.json",
        "meta.yaml",
    }


def test_bad_layout_is_rejected(tmp_path: Path) -> None:
    fx.write_a(tmp_path)
    (tmp_path / "es" / "stray.txt").write_text("x", encoding="utf-8")
    (tmp_path / "Bad").mkdir()
    (tmp_path / "es" / "bank-a" / "Upper").mkdir()
    found = run(tmp_path)
    assert {f.code for f in found} == {"E_COM_STRUCTURE"}
    assert len(found) == 3


def test_meta_must_be_strict(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    mutate(folder, "meta.yaml", lambda t: t + "extra: 1\n")
    assert "E_PROFILE_UNKNOWN_KEY" in codes(run(tmp_path)) or "E_PROFILE_VALUE" in codes(
        run(tmp_path)
    )
    (folder / "meta.yaml").write_text(fx.META.replace('"2026-11"', "2026-11-05"), encoding="utf-8")
    assert codes(run(tmp_path)) & {"E_PROFILE_VALUE", "E_PROFILE_YAML"}
    (folder / "meta.yaml").write_text(
        fx.META.replace("country: es", "country: fr"), encoding="utf-8"
    )
    assert "E_COM_META_COUNTRY" in codes(run(tmp_path))


def test_meta_document_over_200_characters_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    long = fx.META.replace("Invented ledger download", "x" * 201)
    (folder / "meta.yaml").write_text(long, encoding="utf-8")
    assert "E_PROFILE_VALUE" in codes(run(tmp_path))


def test_personal_name_in_meta_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    (folder / "meta.yaml").write_text(
        fx.META.replace("Invented ledger download", "Ledger of Carlos"), encoding="utf-8"
    )
    assert "E_COM_PERSONAL_DATA" in codes(run(tmp_path))


def test_sample_type_must_match_the_profile(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    (folder / "sample.csv").rename(folder / "sample.html")
    assert "E_COM_SAMPLE_TYPE" in codes(run(tmp_path))


def test_old_schema_is_rejected(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    mutate(folder, "profile.yaml", lambda t: t.replace("schema: 1", "schema: 2"))
    assert codes(run(tmp_path)) & {"E_SCHEMA_FUTURE", "E_COM_SCHEMA"}


def test_messages_never_repeat_values(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    mutate(folder, "sample.csv", lambda t: t.replace("Invented deposit", "me@example.invalid"))
    text = "\n".join(str(f) for f in run(tmp_path))
    assert "example.invalid" not in text


# --------------------------------------------------------------------------- helpers


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a: 1\n", False),
        ("# c\na: 1\n", True),
        ("a: 1  # c\n", True),
        ('a: "x # y"\n', False),
        ("a: 'x # y'\n", False),
        ("a: 'it''s # y'\n", False),
        ('a: "q\\" # y"\n', False),
        ("a: b#c\n", False),
        ("a: don't #c\n", True),
        ('"k#": 1\n', False),
        ("a:\n  - '#x'\n  - y # z\n", True),
    ],
)
def test_has_yaml_comment(text: str, expected: bool) -> None:
    assert has_yaml_comment(text) is expected


def test_sample_spec_errors_report_only_the_line() -> None:
    with pytest.raises(SampleSpecError) as info:
        parse_sample_spec("@caudal-sample 1\n@type xlsx\n@sheet S\nn:SECRET-VALUE\n")
    assert info.value.line == 4
    assert "SECRET" not in str(info.value)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "@caudal-sample 2\n",
        "@caudal-sample 1\nrow before sheet\n",
        "@caudal-sample 1\n@type csv\n",
        "@caudal-sample 1\n@type xls\n@sheet A\n@sheet B\n",
        "@caudal-sample 1\n@type xlsx\n@sheet A\n\n",
        "@caudal-sample 1\n@type xls\n@sheet A\n@merge A1:B1\n",
        "@caudal-sample 1\n@type xlsx\n@sheet A\nd:2025-13-45\n",
        "@caudal-sample 1\n@type xlsx\n@sheet A\n@unknown\n",
        "@caudal-sample 1\n@type xlsx\n",
    ],
)
def test_sample_spec_rejects(text: str) -> None:
    with pytest.raises(SampleSpecError):
        parse_sample_spec(text)


def test_sample_spec_parses_cells() -> None:
    spec = parse_sample_spec(
        "@caudal-sample 1\n@type xlsx\n@sheet A\n@merge A1:C1\nx | n:1.5 | d:2025-01-02 | s:n:3 |\n@empty\n"
    )
    assert spec.row_count == 2
    row = spec.sheets[0].rows[0]
    assert row[0] == "x" and str(row[1]) == "1.5" and row[3] == "n:3" and row[4] is None
    assert spec.sheets[0].merges == ("A1:C1",)


# --------------------------------------------------------------------------- script


def test_script_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = fx.write_a(tmp_path)
    assert main(["--root", str(tmp_path)]) == 0
    assert main(["--root", str(tmp_path), str(folder)]) == 0
    (folder / "extra.bin").write_bytes(b"\x00")
    assert main(["--root", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "E_COM_EXTRA_FILE" in err


def test_script_print_expected(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = fx.write_a(tmp_path)
    assert main(["--root", str(tmp_path), "--print-expected", str(folder)]) == 0
    assert json.loads(capsys.readouterr().out) == fx.EXPECTED_A


def test_check_folder_reports_summary(tmp_path: Path) -> None:
    folder = fx.write_a(tmp_path)
    result = check_folder(folder, "es/bank-a/ledger")
    assert result.findings == [] and result.summary is not None
    assert result.summary.counts["rows"] == 3
