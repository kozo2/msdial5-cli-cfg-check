"""Tests for cross-file, CLI-context, and writability checks (XCHK001-XCHK006)."""

from __future__ import annotations

import os
import stat
import sys
from pathlib import Path

import pytest

from msdial5_cli_cfg_check import Severity, validate_run


def test_xchk001_002_003_004_cross_file_conflicts(tmp_path: Path) -> None:
    (tmp_path / "s1.mzML").write_text("dummy", encoding="utf-8")
    (tmp_path / "s2.mzML").write_text("dummy", encoding="utf-8")
    csv_path = tmp_path / "files.csv"
    csv_path.write_text(
        "file_path,file_name,file_type\n"
        "s1.mzML,s1,Sample\n"
        "s2.mzML,s2,Sample\n",
        encoding="utf-8",
    )
    method = tmp_path / "method.txt"
    method.write_text(
        "Machine category: GCMS\n"
        "Acquisition type: AIF\n"
        "Remove feature based on peak height fold-change: True\n"
        "Alignment reference file ID: 5\n",
        encoding="utf-8",
    )
    report = validate_run(
        mode="lcms",
        input_path=csv_path,
        method_path=method,
        output_dir=tmp_path / "out",
        cwd=tmp_path,
    )
    codes = {d.code for d in report.diagnostics}
    assert {"XCHK001", "XCHK002", "XCHK003", "XCHK004"}.issubset(codes)
    assert not report.ok


def test_xchk005_output_is_file(tmp_path: Path) -> None:
    (tmp_path / "s1.mzML").write_text("dummy", encoding="utf-8")
    csv_path = tmp_path / "files.csv"
    csv_path.write_text("file_path\ns1.mzML\n", encoding="utf-8")
    method = tmp_path / "method.txt"
    method.write_text("Ion mode: Positive\nMachine category: LCMS\n", encoding="utf-8")
    out_file = tmp_path / "not_a_dir.txt"
    out_file.write_text("oops", encoding="utf-8")

    report = validate_run(
        mode="lcms",
        input_path=csv_path,
        method_path=method,
        output_dir=out_file,
        cwd=tmp_path,
    )
    assert any(d.code == "XCHK005" and d.severity == Severity.ERROR for d in report.diagnostics)


@pytest.mark.skipif(
    sys.platform == "win32" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="POSIX chmod read-only directory test requires non-root POSIX",
)
def test_xchk005_unwritable_raw_directory(tmp_path: Path) -> None:
    ro_dir = tmp_path / "readonly_raw"
    ro_dir.mkdir()
    raw_file = ro_dir / "s1.mzML"
    raw_file.write_text("dummy", encoding="utf-8")

    csv_path = tmp_path / "files.csv"
    csv_path.write_text("file_path\nreadonly_raw/s1.mzML\n", encoding="utf-8")
    method = tmp_path / "method.txt"
    method.write_text("Ion mode: Positive\nMachine category: LCMS\n", encoding="utf-8")

    ro_dir.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        report = validate_run(
            mode="lcms",
            input_path=csv_path,
            method_path=method,
            output_dir=tmp_path / "out",
            cwd=tmp_path,
        )
        assert any(d.code == "XCHK005" and d.severity == Severity.ERROR for d in report.diagnostics)
    finally:
        ro_dir.chmod(stat.S_IRWXU)


def test_xchk006_folder_input_and_negative_target_mz(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty"
    empty_dir.mkdir()
    method = tmp_path / "method.txt"
    method.write_text("Ion mode: Positive\nMachine category: LCMS\n", encoding="utf-8")

    report = validate_run(
        mode="lcms",
        input_path=empty_dir,
        method_path=method,
        target_mz=-10.0,
        cwd=tmp_path,
    )
    xchk006 = [d for d in report.diagnostics if d.code == "XCHK006"]
    assert len(xchk006) == 2


def test_dev_order_problems_with_blank_interpolation_is_error(tmp_path: Path) -> None:
    (tmp_path / "b1.mzML").write_text("dummy", encoding="utf-8")
    csv_path = tmp_path / "files.csv"
    csv_path.write_text(
        "file_path,file_type,analytical_order\nb1.mzML,Blank,2.5\n",
        encoding="utf-8",
    )
    method = tmp_path / "method.txt"
    method.write_text(
        "Ion mode: Positive\n"
        "Machine category: LCMS\n"
        "Automatic RT correction interpolate blanks by analytical order: True\n",
        encoding="utf-8",
    )
    report = validate_run(
        mode="lcms",
        input_path=csv_path,
        method_path=method,
        cwd=tmp_path,
        msdial_version="dev",
    )
    assert any(d.code == "CSV018" and d.severity == Severity.ERROR for d in report.diagnostics)
