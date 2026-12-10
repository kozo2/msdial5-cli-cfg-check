"""Tests for LC-MS MSP and Text annotator settings TSV validation (ANN001-ANN006)."""

from __future__ import annotations

from pathlib import Path

from msdial5_cli_cfg_check import Severity, validate_method_file


def test_valid_msp_and_text_annotator_tsvs_pass(tmp_path: Path) -> None:
    (tmp_path / "exp.msp").write_text("NAME: Foo\n", encoding="utf-8")
    (tmp_path / "pred.msp").write_text("NAME: Bar\n", encoding="utf-8")
    (tmp_path / "std.txt").write_text("Name\tmz\tRT\nFoo\t100.1\t1.0\n", encoding="utf-8")

    msp_tsv = tmp_path / "msp_annotators.tsv"
    msp_tsv.write_text(
        "annotator_id\tmsp_file_path\tpriority\tlibrary_kind\tsuggestions\tms1_tolerance\n"
        "exp_lib\texp.msp\t1\tacquired\ttrue\t0.01\n"
        "pred_lib\tpred.msp\t2\tpredicted\tfalse\t0.015\n",
        encoding="utf-8",
    )
    text_tsv = tmp_path / "text_annotators.tsv"
    text_tsv.write_text(
        "annotator_id\ttext_db_file_path\tpriority\trt_tolerance\n"
        "std_lib\tstd.txt\t1\t0.5\n",
        encoding="utf-8",
    )
    method = tmp_path / "method.txt"
    method.write_text(
        "MSP annotator settings file path: msp_annotators.tsv\n"
        "Text annotator settings file path: text_annotators.tsv\n",
        encoding="utf-8",
    )
    report = validate_method_file(method, mode="lcms", cwd=tmp_path)
    assert report.ok
    assert report.summary.warnings == 0


def test_ann001_missing_tsv_has_no_cwd_fallback(tmp_path: Path) -> None:
    sub = tmp_path / "sub"
    sub.mkdir()
    (tmp_path / "msp.tsv").write_text("msp_file_path\n", encoding="utf-8")
    method = sub / "method.txt"
    method.write_text("MSP annotator settings file path: msp.tsv\n", encoding="utf-8")

    report = validate_method_file(method, mode="lcms", cwd=tmp_path)
    assert any(d.code == "ANN001" and d.severity == Severity.ERROR for d in report.diagnostics)


def test_ann002_missing_required_column_and_non_ascii(tmp_path: Path) -> None:
    tsv = tmp_path / "bad.tsv"
    tsv.write_bytes("annotator_id\tnotes\nid1\tμM\n".encode())
    method = tmp_path / "method.txt"
    method.write_text("MSP annotator settings file path: bad.tsv\n", encoding="utf-8")
    report = validate_method_file(method, mode="lcms", cwd=tmp_path)
    ann002 = [d for d in report.diagnostics if d.code == "ANN002"]
    assert len(ann002) == 2


def test_ann003_004_005_006_row_validation(tmp_path: Path) -> None:
    (tmp_path / "lib.msp").write_text("NAME: A\n", encoding="utf-8")
    tsv = tmp_path / "rows.tsv"
    tsv.write_text(
        "annotator_id\tmsp_file_path\tpriority\ttarget_omics\tlibrary_kind\tsuggestions\tms1_tolerance\tuse_ccs_for_scoring\n"
        "a1\tlib.msp\t1\tMetabolomics\tacquired\tflase\t0,01\tmaybe\n"
        "a1\tlib.msp\t2\tMetabolomics\tacquired\ttrue\t0.01\ttrue\n"
        "a2\tlib.msp\tbad\tProteomics\tunknown_kind\ttrue\t0.01\t1\n"
        "a3\tlib.msp\t3\tLipidomics\tpredicted\tfalse\t0.01\t0\n"
        "a4\tmissing.msp\t4\tLipidomics\tacquired\ttrue\t0.01\ttrue\n",
        encoding="utf-8",
    )
    method = tmp_path / "method.txt"
    method.write_text("MSP annotator settings file path: rows.tsv\n", encoding="utf-8")
    report = validate_method_file(method, mode="lcms", cwd=tmp_path)
    codes = {d.code for d in report.diagnostics}
    assert {"ANN003", "ANN004", "ANN005", "ANN006"}.issubset(codes)
    assert any(d.code == "ANN003" and d.severity == Severity.ERROR for d in report.diagnostics)
