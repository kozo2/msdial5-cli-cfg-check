"""Tests for opt-in .mzML XML header inspection (RAW001-RAW003)."""

from __future__ import annotations

from pathlib import Path

from msdial5_cli_cfg_check import Severity, validate_run
from msdial5_cli_cfg_check.validators.raw_mzml import inspect_mzml_headers


def _write_mzml(
    path: Path,
    *,
    polarity: str = "Negative",
    ms1_rep: str = "Centroid",
    ms2_rep: str = "Centroid",
    ms2_ce: float | None = 20.0,
) -> None:
    pol_cv = "MS:1000130" if polarity == "Positive" else "MS:1000129"
    ms1_cv = "MS:1000127" if ms1_rep == "Centroid" else "MS:1000128"
    ms2_cv = "MS:1000127" if ms2_rep == "Centroid" else "MS:1000128"
    ce_xml = (
        f'<cvParam cvRef="MS" accession="MS:1000045" name="collision energy" value="{ms2_ce}"/>'
        if ms2_ce is not None
        else ""
    )
    xml = f"""<?xml version="1.0" encoding="utf-8"?>
<mzML xmlns="http://psi.hupo.org/ms/mzml">
  <run id="r1">
    <spectrumList count="2">
      <spectrum index="0" id="scan=1">
        <cvParam cvRef="MS" accession="MS:1000511" name="ms level" value="1"/>
        <cvParam cvRef="MS" accession="{ms1_cv}" name="spectrum rep" value=""/>
        <cvParam cvRef="MS" accession="{pol_cv}" name="polarity" value=""/>
      </spectrum>
      <spectrum index="1" id="scan=2">
        <cvParam cvRef="MS" accession="MS:1000511" name="ms level" value="2"/>
        <cvParam cvRef="MS" accession="{ms2_cv}" name="spectrum rep" value=""/>
        <cvParam cvRef="MS" accession="{pol_cv}" name="polarity" value=""/>
        <precursorList count="1">
          <precursor>
            <activation>
              {ce_xml}
            </activation>
          </precursor>
        </precursorList>
      </spectrum>
    </spectrumList>
  </run>
</mzML>
"""
    path.write_text(xml, encoding="utf-8")


def test_raw_mzml_matching_headers_produce_no_diagnostics(tmp_path: Path) -> None:
    mzml = tmp_path / "ok.mzML"
    _write_mzml(mzml, polarity="Negative", ms1_rep="Centroid", ms2_rep="Centroid", ms2_ce=25.0)
    diags = inspect_mzml_headers(
        mzml,
        expected_ion_mode="Negative",
        expected_ms1_data_type="Centroid",
        expected_ms2_data_type="Centroid",
        acquisition_type="AIF",
    )
    assert diags == []


def test_raw001_002_003_mismatches_detected(tmp_path: Path) -> None:
    mzml = tmp_path / "mismatch.mzML"
    _write_mzml(mzml, polarity="Positive", ms1_rep="Profile", ms2_rep="Profile", ms2_ce=0.0)
    csv_path = tmp_path / "files.csv"
    csv_path.write_text("file_path,acquisition_type\nmismatch.mzML,AIF\n", encoding="utf-8")
    method = tmp_path / "method.txt"
    method.write_text(
        "Ion mode: Negative\n"
        "MS1 data type: Centroid\n"
        "MS2 data type: Centroid\n"
        "Machine category: LCMS\n",
        encoding="utf-8",
    )
    report = validate_run(
        mode="lcms",
        input_path=csv_path,
        method_path=method,
        cwd=tmp_path,
        inspect_raw=True,
    )
    codes = {d.code for d in report.diagnostics}
    assert {"RAW001", "RAW002", "RAW003"}.issubset(codes)
    assert any(d.code == "RAW001" and d.severity == Severity.ERROR for d in report.diagnostics)
    assert any(d.code == "RAW003" and d.severity == Severity.ERROR for d in report.diagnostics)


def test_raw001_corrupt_mzml_xml(tmp_path: Path) -> None:
    bad = tmp_path / "corrupt.mzML"
    bad.write_text("<mzML><broken", encoding="utf-8")
    diags = inspect_mzml_headers(bad, expected_ion_mode="Positive")
    assert len(diags) == 1
    assert diags[0].code == "RAW001"
    assert diags[0].severity == Severity.ERROR
