"""Tests for MS-DIAL 5 input CSV validation (CSV001-CSV022)."""

from __future__ import annotations

import codecs
from pathlib import Path

from msdial5_cli_cfg_check import Severity, validate_input_csv


def _touch_raw(root: Path, rel: str) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("dummy", encoding="utf-8")
    return p


def test_zenodo_demo_csv_passes_cleanly(tmp_path: Path) -> None:
    demo_dir = tmp_path / "zenodo18336159"
    files = [
        ("20230406_blank_NEG_1.mzML", "20230406_blank_NEG_1", "Blank", "Blank", 1),
        ("20230406_feces_1_NEG.mzML", "20230406_feces_1_NEG", "Sample", "feces", 2),
        ("20230407_plasma_1_NEG.mzML", "20230407_plasma_1_NEG", "Sample", "plasma", 3),
    ]
    rows = [
        "file_path,file_name,file_type,class_id,acquisition_type,batch_order,analytical_order,factor,Included"
    ]
    for fname, stem, ftype, cls, order in files:
        _touch_raw(demo_dir, fname)
        rows.append(f"zenodo18336159/{fname},{stem},{ftype},{cls},DDA,1,{order},1,TRUE")

    csv_path = demo_dir / "consoleapp_demo_csvimportfiles.csv"
    csv_path.write_bytes(codecs.BOM_UTF8 + ("\n".join(rows) + "\n").encode("utf-8"))

    report = validate_input_csv(csv_path, cwd=tmp_path)
    assert report.ok
    assert report.summary.warnings == 0


def test_csv001_non_csv_extension(tmp_path: Path) -> None:
    _touch_raw(tmp_path, "s1.mzML")
    tsv_path = tmp_path / "samples.txt"
    tsv_path.write_text("file_path\ns1.mzML\n", encoding="utf-8")
    report = validate_input_csv(tsv_path, cwd=tmp_path)
    codes = {d.code for d in report.diagnostics}
    assert "CSV001" in codes
    assert not report.ok


def test_csv002_non_ascii_without_bom_vs_with_bom(tmp_path: Path) -> None:
    _touch_raw(tmp_path, "s1.mzML")
    csv_no_bom = tmp_path / "nobom.csv"
    csv_no_bom.write_bytes("file_path,class_id\ns1.mzML,café\n".encode())
    report_no_bom = validate_input_csv(csv_no_bom, cwd=tmp_path)
    assert any(d.code == "CSV002" and d.severity == Severity.ERROR for d in report_no_bom.diagnostics)

    csv_with_bom = tmp_path / "withbom.csv"
    csv_with_bom.write_bytes(codecs.BOM_UTF8 + "file_path,class_id\ns1.mzML,café\n".encode())
    report_bom = validate_input_csv(csv_with_bom, cwd=tmp_path)
    assert report_bom.ok


def test_csv003_semicolon_delimiter_and_csv004_missing_file_path(tmp_path: Path) -> None:
    csv_path = tmp_path / "semi.csv"
    csv_path.write_text("file_path;file_name\ns1.mzML;s1\n", encoding="utf-8")
    report = validate_input_csv(csv_path, cwd=tmp_path)
    codes = {d.code for d in report.diagnostics}
    assert "CSV003" in codes
    assert "CSV004" in codes


def test_csv005_006_007_008_009_010_formatting_and_headers(tmp_path: Path) -> None:
    _touch_raw(tmp_path, "s1.mzML")
    _touch_raw(tmp_path, "s2.mzML")
    csv_path = tmp_path / "traps.csv"
    csv_path.write_text(
        "# comment line\n"
        '"file_path",file_name,file_name,file_typ,Included\n'
        's1.mzML, s1 ,dup,Sample,FALSE\n'
        "\n"
        's2.mzML,"s2",dup,Sample,TRUE,extra\n',
        encoding="utf-8",
    )
    # Note: quoted "file_path" header breaks CSV004 too; let's test unquoted file_path separately
    report = validate_input_csv(csv_path, cwd=tmp_path)
    codes = {d.code for d in report.diagnostics}
    assert "CSV004" in codes
    assert "CSV005" in codes
    assert "CSV006" in codes
    assert "CSV007" in codes
    assert "CSV008" in codes
    assert "CSV009" in codes
    assert "CSV010" in codes


def test_csv011_012_013_014_021_paths_and_names(tmp_path: Path) -> None:
    _touch_raw(tmp_path, "a.mzML")
    _touch_raw(tmp_path, "bad.txt")
    csv_path = tmp_path / "names.csv"
    csv_path.write_text(
        "file_path,file_name,class_id\n"
        ",empty_path,g1\n"
        "missing.mzML,s1,g1\n"
        "bad.txt,s2,g1\n"
        "a.mzML,,\n"
        "a.mzML,dup_name,grp|1\n"
        "a.mzML,dup_name,g2\n",
        encoding="utf-8",
    )
    report_align = validate_input_csv(csv_path, cwd=tmp_path, together_with_alignment=True)
    by_code = {d.code: d for d in report_align.diagnostics}
    assert "CSV011" in by_code
    assert "CSV012" in by_code
    assert "CSV013" in by_code and by_code["CSV013"].severity == Severity.ERROR
    assert "CSV014" in by_code
    assert "CSV021" in by_code

    report_no_align = validate_input_csv(csv_path, cwd=tmp_path, together_with_alignment=False)
    csv013 = [d for d in report_no_align.diagnostics if d.code == "CSV013"]
    assert csv013 and csv013[0].severity == Severity.WARNING


def test_csv015_016_017_018_019_020_022_semantic_traps(tmp_path: Path) -> None:
    _touch_raw(tmp_path, "s1.mzML")
    _touch_raw(tmp_path, "s2.abf")
    _touch_raw(tmp_path, "s3.mzML")
    _touch_raw(tmp_path, "s4.mzML")
    csv_path = tmp_path / "semantic.csv"
    csv_path.write_text(
        "file_path,file_name,file_type,class_id,acquisition_type,batch_order,analytical_order,factor\n"
        "s1.mzML,s1,UnknownType,shared,DIA,1.0,0,abc\n"
        "s2.abf,s2,Blank,shared,None,1,1,-2\n"
        "s3.mzML,s3,99,g3,99,1,1,1\n"
        "s4.mzML,s4,Sample,g4,SWATH-MS,1,2,1\n",
        encoding="utf-8",
    )
    report = validate_input_csv(csv_path, cwd=tmp_path, msdial_version="5.5.261105")
    codes = {d.code for d in report.diagnostics}
    for expected in ("CSV015", "CSV016", "CSV017", "CSV018", "CSV019", "CSV020", "CSV022"):
        assert expected in codes, f"Missing {expected} in {codes}"

    # Verify DIA triggers ERROR specifically
    dia_errors = [
        d for d in report.diagnostics if d.code == "CSV017" and d.severity == Severity.ERROR
    ]
    assert len(dia_errors) == 1


def test_csv018_float_whole_order_differs_between_v55_and_dev(tmp_path: Path) -> None:
    _touch_raw(tmp_path, "s1.mzML")
    csv_path = tmp_path / "orders.csv"
    csv_path.write_text(
        "file_path,batch_order,analytical_order\ns1.mzML,1.0,2.0\n",
        encoding="utf-8",
    )
    v55_report = validate_input_csv(csv_path, cwd=tmp_path, msdial_version="5.5.261105")
    assert any(d.code == "CSV018" for d in v55_report.diagnostics)

    dev_report = validate_input_csv(csv_path, cwd=tmp_path, msdial_version="dev")
    assert not any(d.code == "CSV018" for d in dev_report.diagnostics)


def test_vendor_directory_supported_in_csv(tmp_path: Path) -> None:
    vendor_dir = tmp_path / "sample1.d"
    vendor_dir.mkdir()
    csv_path = tmp_path / "vendor.csv"
    csv_path.write_text("file_path,file_name\nsample1.d,sample1\n", encoding="utf-8")
    report = validate_input_csv(csv_path, cwd=tmp_path)
    assert report.ok
    assert report.summary.warnings == 0
