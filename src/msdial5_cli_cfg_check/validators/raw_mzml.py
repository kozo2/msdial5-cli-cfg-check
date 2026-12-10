"""Opt-in lightweight streaming XML header inspection for .mzML files (RAW001-RAW003)."""

from __future__ import annotations

import contextlib
import xml.etree.ElementTree as ET
from pathlib import Path

from ..diagnostics import Diagnostic, Severity

# PSI-MS controlled vocabulary accessions
_CV_MS_LEVEL = "MS:1000511"
_CV_CENTROID = "MS:1000127"
_CV_PROFILE = "MS:1000128"
_CV_NEGATIVE = "MS:1000129"
_CV_POSITIVE = "MS:1000130"
_CV_COLLISION_ENERGY = "MS:1000045"


def _local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def inspect_mzml_headers(
    mzml_path: Path,
    *,
    expected_ion_mode: str | None = None,
    expected_ms1_data_type: str | None = None,
    expected_ms2_data_type: str | None = None,
    acquisition_type: str | None = None,
    max_spectra: int = 40,
) -> list[Diagnostic]:
    """Stream the first `max_spectra` spectra of an .mzML file to detect fatal mismatches.

    Checks:
        - RAW001: Scan polarity vs method Ion mode
        - RAW002: Centroid/Profile representation vs MS1/MS2 data type
        - RAW003: AIF MS2 scans missing collision energy > 0
    """
    diags: list[Diagnostic] = []
    if mzml_path.suffix.lower() != ".mzml" or not mzml_path.is_file():
        return diags

    polarities: set[str] = set()
    ms1_reps: set[str] = set()
    ms2_reps: set[str] = set()
    ms2_count = 0
    ms2_positive_ce_count = 0

    spectra_seen = 0
    in_spectrum = False
    cur_ms_level: int | None = None
    cur_rep: str | None = None
    cur_polarity: str | None = None
    cur_has_positive_ce = False

    try:
        for event, elem in ET.iterparse(mzml_path, events=("start", "end")):
            tag = _local_tag(elem.tag)
            if event == "start" and tag == "spectrum":
                in_spectrum = True
                cur_ms_level = None
                cur_rep = None
                cur_polarity = None
                cur_has_positive_ce = False
            elif event == "end" and in_spectrum and tag == "cvParam":
                acc = elem.attrib.get("accession", "")
                val = elem.attrib.get("value", "")
                if acc == _CV_MS_LEVEL:
                    with contextlib.suppress(ValueError):
                        cur_ms_level = int(val)
                elif acc == _CV_CENTROID:
                    cur_rep = "Centroid"
                elif acc == _CV_PROFILE:
                    cur_rep = "Profile"
                elif acc == _CV_POSITIVE:
                    cur_polarity = "Positive"
                elif acc == _CV_NEGATIVE:
                    cur_polarity = "Negative"
                elif acc == _CV_COLLISION_ENERGY:
                    try:
                        if float(val) > 0:
                            cur_has_positive_ce = True
                    except ValueError:
                        pass
            elif event == "end" and tag == "spectrum":
                in_spectrum = False
                spectra_seen += 1
                if cur_polarity is not None:
                    polarities.add(cur_polarity)
                if cur_ms_level == 1 and cur_rep is not None:
                    ms1_reps.add(cur_rep)
                elif cur_ms_level == 2:
                    ms2_count += 1
                    if cur_rep is not None:
                        ms2_reps.add(cur_rep)
                    if cur_has_positive_ce:
                        ms2_positive_ce_count += 1
                elem.clear()
                if spectra_seen >= max_spectra:
                    break
            elif event == "end" and tag == "binaryDataArray":
                elem.clear()
    except ET.ParseError as exc:
        diags.append(
            Diagnostic(
                code="RAW001",
                severity=Severity.ERROR,
                file=str(mzml_path),
                message=f"Could not parse .mzML XML structure: {exc}",
                hint="Verify the .mzML file is valid and not truncated or corrupted.",
            )
        )
        return diags

    file_str = str(mzml_path)

    # RAW001: Polarity vs Ion mode
    if expected_ion_mode is not None and polarities and expected_ion_mode not in polarities:
        observed = ", ".join(sorted(polarities))
        diags.append(
            Diagnostic(
                code="RAW001",
                severity=Severity.ERROR,
                file=file_str,
                field="Ion mode",
                message=(
                    f"Raw .mzML scan polarity is {observed}, which disagrees with method "
                    f"'Ion mode: {expected_ion_mode}'. MS-DIAL will not complete if Ion mode mismatches raw data."
                ),
                hint=f"Change 'Ion mode' in the method file to '{next(iter(polarities))}' or check the raw file.",
            )
        )

    # RAW002: Centroid vs Profile
    if expected_ms1_data_type is not None and ms1_reps and expected_ms1_data_type not in ms1_reps:
        observed = ", ".join(sorted(ms1_reps))
        diags.append(
            Diagnostic(
                code="RAW002",
                severity=Severity.WARNING,
                file=file_str,
                field="MS1 data type",
                message=(
                    f"Observed MS1 spectrum representation is {observed}, disagreeing with "
                    f"'MS1 data type: {expected_ms1_data_type}'."
                ),
                hint=f"Set 'MS1 data type: {next(iter(ms1_reps))}' in the method file.",
            )
        )

    if expected_ms2_data_type is not None and ms2_reps and expected_ms2_data_type not in ms2_reps:
        observed = ", ".join(sorted(ms2_reps))
        diags.append(
            Diagnostic(
                code="RAW002",
                severity=Severity.WARNING,
                file=file_str,
                field="MS2 data type",
                message=(
                    f"Observed MS2 spectrum representation is {observed}, disagreeing with "
                    f"'MS2 data type: {expected_ms2_data_type}'."
                ),
                hint=f"Set 'MS2 data type: {next(iter(ms2_reps))}' in the method file.",
            )
        )

    # RAW003: AIF requires MS2 scans with collision energy > 0
    if acquisition_type == "AIF" and ms2_count > 0 and ms2_positive_ce_count == 0:
        diags.append(
            Diagnostic(
                code="RAW003",
                severity=Severity.ERROR,
                file=file_str,
                field="acquisition_type",
                message=(
                    f"File is configured as AIF, but none of the first {ms2_count} MS2 scan(s) "
                    "record a collision energy > 0 (MS:1000045). MS-DIAL stops during AIF deconvolution."
                ),
                hint="Verify collision energy metadata in the mzML file or check whether the file is SWATH/DDA.",
            )
        )

    return diags
