"""Tests for MS-DIAL 5 method file validation (MTH001-MTH016)."""

from __future__ import annotations

import codecs
from pathlib import Path

from msdial5_cli_cfg_check import Severity, validate_method_file


def test_clean_lcms_method_file_passes(tmp_path: Path) -> None:
    msp = tmp_path / "lib.msp"
    msp.write_text("NAME: Test\n", encoding="utf-8")
    method = tmp_path / "method.txt"
    method.write_text(
        "# LC-MS method\n"
        "MS1 data type: Centroid\n"
        "MS2 data type: Centroid\n"
        "Ion mode: Negative\n"
        "Target omics: Lipidomics\n"
        "Machine category: LCMS\n"
        "Msp file path: lib.msp\n"
        "Isotope text DB file path:\n"
        "Retention time begin: 0\n"
        "Retention time end: 20\n"
        "Minimum peak height: 1000.0\n"
        "Searched adduct ions: [M-H]-, [M+HCOO]-\n"
        "Exclude mass list: 149:0.5; 207 0.5\n"
        "Number of threads: 4\n",
        encoding="utf-8",
    )
    report = validate_method_file(method, mode="lcms", cwd=tmp_path)
    assert report.ok
    assert report.summary.warnings == 0
    assert report.method_keys is not None
    assert "Isotope text DB file path" in report.method_keys.blank
    assert "Ion mode" in report.method_keys.applied


def test_mth001_002_003_004_005_006_007_008_syntax_and_types(tmp_path: Path) -> None:
    method = tmp_path / "bad_method.txt"
    method.write_text(
        "Malformed line without separator\n"
        "Minimum peak height: 1000 # inline comment\n"
        "Export as mztabM format: False\n"
        "Minmum peak height: 500\n"
        "Drift time begin: 0\n"
        "Number of threads: 0\n"
        "Number of threads: 4\n"
        "Together with alignment: yes\n"
        "Retention time begin: 15\n"
        "Retention time end: 10\n"
        "Msp file path:\n",
        encoding="utf-8",
    )
    report = validate_method_file(method, mode="lcms", cwd=tmp_path, msdial_version="5.5.261105")
    codes = {d.code for d in report.diagnostics}
    for expected in ("MTH001", "MTH002", "MTH003", "MTH004", "MTH005", "MTH006", "MTH007", "MTH008"):
        assert expected in codes, f"Missing {expected} in {codes}"
    assert report.method_keys is not None
    assert "Export as mztabM format" in report.method_keys.unrecognised
    assert any(r.key == "Number of threads" and r.used == "4" for r in report.method_keys.repeated)


def test_mth009_blank_filtering_conflicts(tmp_path: Path) -> None:
    m1 = tmp_path / "both_shorthands.txt"
    m1.write_text(
        "Sample max / blank average: 5\nSample average / blank average: 5\n",
        encoding="utf-8",
    )
    r1 = validate_method_file(m1, mode="lcms", cwd=tmp_path)
    assert any(d.code == "MTH009" and d.severity == Severity.ERROR for d in r1.diagnostics)

    m2 = tmp_path / "mode_disagrees.txt"
    m2.write_text(
        "Blank filtering: SampleAveOverBlankAve\nSample max / blank average: 5\n",
        encoding="utf-8",
    )
    r2 = validate_method_file(m2, mode="lcms", cwd=tmp_path)
    assert any(d.code == "MTH009" and d.severity == Severity.ERROR for d in r2.diagnostics)

    m3 = tmp_path / "fc_disagrees.txt"
    m3.write_text(
        "Fold change for blank filtering: 3\nSample max / blank average: 5\n",
        encoding="utf-8",
    )
    r3 = validate_method_file(m3, mode="lcms", cwd=tmp_path)
    assert any(d.code == "MTH009" and d.severity == Severity.ERROR for d in r3.diagnostics)

    m4 = tmp_path / "consistent.txt"
    m4.write_text(
        "Blank filtering: SampleMaxOverBlankAve\n"
        "Fold change for blank filtering: 5\n"
        "Sample max / blank average: 5\n",
        encoding="utf-8",
    )
    r4 = validate_method_file(m4, mode="lcms", cwd=tmp_path)
    assert not any(d.code == "MTH009" for d in r4.diagnostics)


def test_mth010_library_path_resolution_cwd_fallback_and_ambiguity(tmp_path: Path) -> None:
    sub = tmp_path / "method_dir"
    sub.mkdir()
    cwd_lib = tmp_path / "only_cwd.msp"
    cwd_lib.write_text("NAME: CWD\n", encoding="utf-8")

    # Different files in both method_dir and cwd
    (sub / "both.msp").write_text("NAME: METHOD\n", encoding="utf-8")
    (tmp_path / "both.msp").write_text("NAME: CWD_OTHER\n", encoding="utf-8")

    method = sub / "method.txt"
    method.write_text(
        "Msp file path: only_cwd.msp\n"
        "Lbm file path: both.msp\n"
        "Text DB file path: missing.txt\n",
        encoding="utf-8",
    )
    report = validate_method_file(method, mode="lcms", cwd=tmp_path)
    mth010 = [d for d in report.diagnostics if d.code == "MTH010"]
    assert any("working directory fallback" in d.message for d in mth010)
    assert any("DIFFERENT files" in d.message for d in mth010)
    assert any(d.severity == Severity.ERROR and "missing.txt" in d.message for d in mth010)
    assert any("Unexpected extension '.msp'" in d.message for d in mth010)


def test_mth011_012_013_014_015_016_source_verified_traps(tmp_path: Path) -> None:
    method = tmp_path / "traps.txt"
    content = (
        "# non-ascii comment: μM\n"
        "Searched lipid class: PC [M-H]-; bad_entry\n"
        "Ion mode: Negative\n"
        "Machine category: lcms\n"
        "Solvent type: ch3coonh4\n"
        "Searched adduct ions: [M+H]+, invalid_adduct\n"
        "Exclude mass list: 149:0\n"
        "Automatic RT correction preview only: maybe\n"
    )
    method.write_bytes(content.encode("utf-8"))  # No BOM!

    report = validate_method_file(method, mode="lcms", cwd=tmp_path)
    codes = {d.code for d in report.diagnostics}
    for expected in ("MTH011", "MTH012", "MTH013", "MTH014", "MTH015", "MTH016"):
        assert expected in codes, f"Missing {expected} in {codes}"

    # With UTF-8 BOM, MTH012 disappears
    method_bom = tmp_path / "bom.txt"
    method_bom.write_bytes(codecs.BOM_UTF8 + "Ion mode: Positive\n# μM\n".encode())
    report_bom = validate_method_file(method_bom, mode="lcms", cwd=tmp_path)
    assert not any(d.code == "MTH012" for d in report_bom.diagnostics)


def test_mth015_suspicious_large_tolerance_warning(tmp_path: Path) -> None:
    method = tmp_path / "ex.txt"
    method.write_text("Exclude mass list: 149 207\n", encoding="utf-8")
    report = validate_method_file(method, mode="lcms", cwd=tmp_path)
    assert report.ok
    assert any(d.code == "MTH015" and d.severity == Severity.WARNING for d in report.diagnostics)


def test_mth016_gcms_isnominal_override_and_utf8_no_bom(tmp_path: Path) -> None:
    method = tmp_path / "gcms.txt"
    method.write_bytes(
        "# GC-MS μM\nAccuracy type: IsNominal\nMass slice width: 0.1\nMS1 tolerance for centroid: 0.01\n".encode()
    )
    report = validate_method_file(method, mode="gcms", cwd=tmp_path)
    # gcms uses UTF-8, so NO MTH012!
    assert not any(d.code == "MTH012" for d in report.diagnostics)
    assert any(d.code == "MTH016" for d in report.diagnostics)
    assert report.method_keys is not None
    assert len(report.method_keys.overridden) == 2


def test_dev_profile_recognizes_export_mztabm_and_not_applicable_auto_rt(tmp_path: Path) -> None:
    method = tmp_path / "dev_gcms.txt"
    method.write_text(
        "Export as mztabM format: False\n"
        "Execute automatic RT correction for alignment: True\n",
        encoding="utf-8",
    )
    report = validate_method_file(method, mode="gcms", cwd=tmp_path, msdial_version="dev")
    assert report.ok
    assert report.method_keys is not None
    assert "Export as mztabM format" in report.method_keys.applied
    assert "Execute automatic RT correction for alignment" in report.method_keys.not_applicable
