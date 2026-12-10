"""End-to-end tests for the msdial5-cfg-check CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from msdial5_cli_cfg_check.cli import main


def test_cli_lcms_json_pass_and_strict_mode(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "s1.mzML").write_text("dummy", encoding="utf-8")
    csv_path = tmp_path / "files.csv"
    csv_path.write_text("file_path,file_name\ns1.mzML,s1\n", encoding="utf-8")
    method = tmp_path / "method.txt"
    method.write_text(
        "Ion mode: Negative\n"
        "Machine category: LCMS\n"
        "Export as mztabM format: True\n",  # warning in 5.5.261105
        encoding="utf-8",
    )

    rc = main(
        [
            "lcms",
            "-i",
            str(csv_path),
            "-m",
            str(method),
            "-o",
            str(tmp_path / "out"),
            "--cwd",
            str(tmp_path),
            "--format",
            "json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["summary"]["warnings"] == 1
    assert "Export as mztabM format" in payload["method_keys"]["unrecognised"]

    # With --strict, the warning causes exit code 1
    rc_strict = main(
        [
            "lcms",
            "-i",
            str(csv_path),
            "-m",
            str(method),
            "--cwd",
            str(tmp_path),
            "--strict",
        ]
    )
    assert rc_strict == 1


def test_cli_check_csv_and_check_method_and_io_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "s1.mzML").write_text("dummy", encoding="utf-8")
    csv_path = tmp_path / "files.csv"
    csv_path.write_text("file_path\ns1.mzML\n", encoding="utf-8")

    assert main(["check-csv", str(csv_path), "--cwd", str(tmp_path)]) == 0
    assert "Result: PASS" in capsys.readouterr().out

    # Non-existent file returns exit code 2
    assert main(["check-csv", str(tmp_path / "nope.csv")]) == 2
    assert main(["check-method", str(tmp_path / "nope.txt")]) == 2


def test_cli_report_schema_outputs_valid_json_schema(
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc = main(["report-schema"])
    assert rc == 0
    schema = json.loads(capsys.readouterr().out)
    assert schema["title"] == "ValidationReport"
    assert "diagnostics" in schema["properties"]
