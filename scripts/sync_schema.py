#!/usr/bin/env python3
"""Generate and verify bundled MS-DIAL 5 method-file JSON schemas.

Grounded in systemsomicslab/MsdialWorkbench C# parser source code:
- MSDIAL-v5.5.261105: tests/MSDIAL5/MsdialCoreTestApp/Parser/ConfigParser.cs
- master (dev): src/MSDIAL5/MsdialIntegrate/Parser/MethodParameterKeys.cs,
                src/MSDIAL5/MsdialIntegrate/Parser/MethodParameterReader.cs,
                tests/MSDIAL5/MsdialCoreTestApp/Parser/ConfigParser.cs

Usage:
    uv run python scripts/sync_schema.py
    uv run python scripts/sync_schema.py --verify-src /path/to/downloaded_cs_files
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from msdial5_cli_cfg_check.schemas.models import (
    ALL_MODES,
    EnumSpec,
    KeyKind,
    KeySpec,
    KnownNoOpKey,
    MethodSchema,
    ProcessingMode,
    RangePairRule,
    VersionFeatures,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
SCHEMAS_DIR = REPO_ROOT / "src" / "msdial5_cli_cfg_check" / "schemas"

NON_DIMS: list[ProcessingMode] = ["lcms", "gcms", "imms", "lcimms"]
NON_LCMS: list[ProcessingMode] = ["gcms", "dims", "imms", "lcimms"]
NON_GCMS: list[ProcessingMode] = ["lcms", "dims", "imms", "lcimms"]
IM_MODES: list[ProcessingMode] = ["imms", "lcimms"]
LCMS_ONLY: list[ProcessingMode] = ["lcms"]
GCMS_ONLY: list[ProcessingMode] = ["gcms"]
LCIMMS_ONLY: list[ProcessingMode] = ["lcimms"]
LCMS_AND_DIMS: list[ProcessingMode] = ["lcms", "dims"]


def _common_keys(*, is_dev: bool) -> list[KeySpec]:
    """Build common parameter keys shared across MS-DIAL 5 console modes."""
    rt_modes: list[ProcessingMode] = LCMS_ONLY if is_dev else list(ALL_MODES)
    rt_na: list[ProcessingMode] = NON_LCMS if is_dev else []

    keys: list[KeySpec] = [
        # --- Data type & project setup ---
        KeySpec(
            canonical_key="ms1 data type",
            display_name="MS1 data type",
            kind=KeyKind.ENUM,
            enum=EnumSpec(values=["Centroid", "Profile"], silent_ignore_on_invalid=True),
        ),
        KeySpec(
            canonical_key="ms2 data type",
            display_name="MS2 data type",
            kind=KeyKind.ENUM,
            enum=EnumSpec(values=["Centroid", "Profile"], silent_ignore_on_invalid=True),
        ),
        KeySpec(
            canonical_key="ion mode",
            display_name="Ion mode",
            kind=KeyKind.ENUM,
            enum=EnumSpec(values=["Positive", "Negative"], silent_ignore_on_invalid=True),
        ),
        KeySpec(
            canonical_key="target omics",
            display_name="Target omics",
            kind=KeyKind.ENUM,
            enum=EnumSpec(values=["Metabolomics", "Lipidomics"], silent_ignore_on_invalid=True),
        ),
        KeySpec(
            canonical_key="acquisition type",
            display_name="Acquisition type",
            kind=KeyKind.ENUM,
            enum=EnumSpec(values=["DDA", "SWATH", "AIF"], silent_ignore_on_invalid=True),
        ),
        KeySpec(
            canonical_key="machine category",
            display_name="Machine category",
            kind=KeyKind.ENUM,
            enum=EnumSpec(
                values=["GCMS", "LCMS", "IMMS", "LCIMMS", "IFMS", "IIMMS", "IDIMS"],
                case_sensitive=True,
                silent_ignore_on_invalid=True,
            ),
            notes="Matched case-sensitively in MS-DIAL; lowercase values are silently ignored.",
        ),
        KeySpec(
            canonical_key="solvent type",
            display_name="Solvent type",
            kind=KeyKind.ENUM,
            enum=EnumSpec(
                values=["CH3COONH4", "HCOONH4", "NH4HCO3"],
                case_sensitive=True,
                silent_ignore_on_invalid=True,
            ),
            notes="Matched case-sensitively in MS-DIAL; lowercase values are silently ignored.",
        ),
        KeySpec(
            canonical_key="searched lipid class",
            display_name="Searched lipid class",
            kind=KeyKind.LIPID_CLASS_LIST,
            notes="Must appear after 'Ion mode' when using Negative mode; filtered immediately on read.",
        ),
        # --- Library & auxiliary file paths ---
        KeySpec(
            canonical_key="msp file path",
            display_name="MSP file path",
            kind=KeyKind.PATH,
            expected_extensions=[".msp"],
        ),
        KeySpec(
            canonical_key="lbm file path",
            display_name="LBM file path",
            kind=KeyKind.PATH,
            expected_extensions=[".lbm", ".lbm2"],
        ),
        KeySpec(
            canonical_key="text db file path",
            display_name="Text DB file path",
            kind=KeyKind.PATH,
            expected_extensions=[".txt", ".tsv"],
        ),
        KeySpec(
            canonical_key="isotope text db file path",
            display_name="Isotope text DB file path",
            kind=KeyKind.PATH,
            expected_extensions=[".txt", ".tsv"],
        ),
        KeySpec(
            canonical_key="compounds library file path for target detection",
            display_name="Compounds library file path for target detection",
            kind=KeyKind.PATH,
            expected_extensions=[".txt", ".tsv"],
        ),
        KeySpec(
            canonical_key="compounds library file path for rt correction",
            display_name="Compounds library file path for RT correction",
            kind=KeyKind.PATH,
            expected_extensions=[".txt", ".tsv"],
        ),
        KeySpec(
            canonical_key="rt correction peak selection file path",
            display_name="RT correction peak selection file path",
            kind=KeyKind.PATH,
            expected_extensions=[".txt", ".tsv", ".csv"],
        ),
        # --- Private version flags ---
        KeySpec(
            canonical_key="is private version of tada",
            display_name="Is private version of TADA",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="is private version",
            display_name="Is private version",
            kind=KeyKind.BOOL,
        ),
        # --- Data collection / ranges ---
        KeySpec(
            canonical_key="retention time begin",
            display_name="Retention time begin",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="retention time end",
            display_name="Retention time end",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ms1 mass range begin",
            display_name="MS1 mass range begin",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ms1 mass range end",
            display_name="MS1 mass range end",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ms2 mass range begin",
            display_name="MS2 mass range begin",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ms2 mass range end",
            display_name="MS2 mass range end",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="accuracy type",
            display_name="Accuracy type",
            kind=KeyKind.ENUM,
            enum=EnumSpec(
                values=["IsNominal", "IsAccurate"],
                silent_ignore_on_invalid=not is_dev,
            ),
        ),
        # --- Centroid & peak detection ---
        KeySpec(
            canonical_key="ms1 tolerance for centroid",
            display_name="MS1 tolerance for centroid",
            aliases=["mass accuracy"],
            kind=KeyKind.FLOAT,
            min_value=0.0,
            exclusive_min=True,
        ),
        KeySpec(
            canonical_key="ms2 tolerance for centroid",
            display_name="MS2 tolerance for centroid",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            exclusive_min=True,
        ),
        KeySpec(
            canonical_key="smoothing method",
            display_name="Smoothing method",
            kind=KeyKind.ENUM,
            enum=EnumSpec(
                values=[
                    "SimpleMovingAverage",
                    "LinearWeightedMovingAverage",
                    "SavitzkyGolayFilter",
                    "BinomialFilter",
                    "LowessFilter",
                    "LoessFilter",
                ],
                silent_ignore_on_invalid=not is_dev,
                accepts_numeric_enum=not is_dev,
            ),
        ),
        KeySpec(
            canonical_key="smoothing level",
            display_name="Smoothing level",
            kind=KeyKind.COUNT,
            min_value=0,
        ),
        KeySpec(
            canonical_key="average peak width",
            display_name="Average peak width",
            kind=KeyKind.COUNT,
            min_value=1,
        ),
        KeySpec(
            canonical_key="minimum peak width",
            display_name="Minimum peak width",
            kind=KeyKind.COUNT,
            min_value=1,
        ),
        KeySpec(
            canonical_key="minimum peak height",
            display_name="Minimum peak height",
            kind=KeyKind.COUNT,
            min_value=0,
        ),
        KeySpec(
            canonical_key="mass slice width",
            display_name="Mass slice width",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            exclusive_min=True,
        ),
        KeySpec(
            canonical_key="max charge number",
            display_name="Max charge number",
            kind=KeyKind.COUNT,
            min_value=1,
        ),
        KeySpec(
            canonical_key="searched adduct ions",
            display_name="Searched adduct ions",
            kind=KeyKind.ADDUCT_LIST,
        ),
        KeySpec(
            canonical_key="exclude mass list",
            display_name="Exclude mass list",
            aliases=["excluded mass list", "exclusion mass list"],
            kind=KeyKind.EXCLUDE_MASS_LIST,
            modes=NON_DIMS,
            notes="Read by lcms, gcms, imms, and lcimms; NOT read by dims.",
        ),
        # --- Deconvolution ---
        KeySpec(
            canonical_key="sigma window value",
            display_name="Sigma window value",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            exclusive_min=True,
        ),
        KeySpec(
            canonical_key="amplitude cut off",
            display_name="Amplitude cut off",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="relative amplitude cut off",
            display_name="Relative amplitude cut off",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="keep isotope range",
            display_name="Keep isotope range",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="exclude after precursor",
            display_name="Exclude after precursor",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="keep original precursor isotopes",
            display_name="Keep original precursor isotopes",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="target ce",
            display_name="Target CE",
            kind=KeyKind.FLOAT,
        ),
        # --- MSP-based annotation ---
        KeySpec(
            canonical_key="rt tolerance for msp-based annotation",
            display_name="RT tolerance for MSP-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ri tolerance for msp-based annotation",
            display_name="RI tolerance for MSP-based annotation",
            aliases=["ri tolerance for identification", "retention index tolerance for identification"],
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ccs tolerance for msp-based annotation",
            display_name="CCS tolerance for MSP-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="mass range begin for msp-based annotation",
            display_name="Mass range begin for MSP-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="mass range end for msp-based annotation",
            display_name="Mass range end for MSP-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="relative amplitude cutoff for msp-based annotation",
            display_name="Relative amplitude cutoff for MSP-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            max_value=100.0,
        ),
        KeySpec(
            canonical_key="absolute amplitude cutoff for msp-based annotation",
            display_name="Absolute amplitude cutoff for MSP-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="weighted dot product cutoff for msp-based annotation",
            display_name="Weighted dot product cutoff for MSP-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="simple dot product cutoff for msp-based annotation",
            display_name="Simple dot product cutoff for MSP-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="reverse dot product cutoff for msp-based annotation",
            display_name="Reverse dot product cutoff for MSP-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="square root of weighted dot product cutoff for msp-based annotation",
            display_name="Square root of weighted dot product cutoff for MSP-based annotation",
            aliases=["weighted dot product cutoff"],
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="square root of simple dot product cutoff for msp-based annotation",
            display_name="Square root of simple dot product cutoff for MSP-based annotation",
            aliases=["simple dot product cutoff"],
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="square root of reverse dot product cutoff for msp-based annotation",
            display_name="Square root of reverse dot product cutoff for MSP-based annotation",
            aliases=["reverse dot product cutoff"],
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="matched peaks percentage cutoff for msp-based annotation",
            display_name="Matched peaks percentage cutoff for MSP-based annotation",
            aliases=["matched peaks percentage cutoff"],
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="minimum spectrum match for msp-based annotation",
            display_name="Minimum spectrum match for MSP-based annotation",
            aliases=["minimum spectrum match"],
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="total score cutoff for msp-based annotation",
            display_name="Total score cutoff for MSP-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ms1 tolerance for msp-based annotation",
            display_name="MS1 tolerance for MSP-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ms2 tolerance for msp-based annotation",
            display_name="MS2 tolerance for MSP-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="use retention information for msp-based annotation scoring",
            display_name="Use retention information for MSP-based annotation scoring",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="use retention information for msp-based annotation filtering",
            display_name="Use retention information for MSP-based annotation filtering",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="use ccs for msp-based annotation scoring",
            display_name="Use CCS for MSP-based annotation scoring",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="use ccs for msp-based annotation filtering",
            display_name="Use CCS for MSP-based annotation filtering",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="only report top hit for msp-based annotation",
            display_name="Only report top hit for MSP-based annotation",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="execute annotation process only for alignment file",
            display_name="Execute annotation process only for alignment file",
            aliases=[
                "execute annotation process only for alignment file for msp-based annotation",
                "execute annotation process only for alignment file for lbm-based annotation",
            ],
            kind=KeyKind.BOOL,
        ),
        # --- LBM-based annotation ---
        KeySpec(
            canonical_key="rt tolerance for lbm-based annotation",
            display_name="RT tolerance for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ri tolerance for lbm-based annotation",
            display_name="RI tolerance for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ccs tolerance for lbm-based annotation",
            display_name="CCS tolerance for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="mass range begin for lbm-based annotation",
            display_name="Mass range begin for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="mass range end for lbm-based annotation",
            display_name="Mass range end for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="relative amplitude cutoff for lbm-based annotation",
            display_name="Relative amplitude cutoff for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            max_value=100.0,
        ),
        KeySpec(
            canonical_key="absolute amplitude cutoff for lbm-based annotation",
            display_name="Absolute amplitude cutoff for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="weighted dot product cutoff for lbm-based annotation",
            display_name="Weighted dot product cutoff for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="simple dot product cutoff for lbm-based annotation",
            display_name="Simple dot product cutoff for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="reverse dot product cutoff for lbm-based annotation",
            display_name="Reverse dot product cutoff for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="square root of weighted dot product cutoff for lbm-based annotation",
            display_name="Square root of weighted dot product cutoff for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="square root of simple dot product cutoff for lbm-based annotation",
            display_name="Square root of simple dot product cutoff for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="square root of reverse dot product cutoff for lbm-based annotation",
            display_name="Square root of reverse dot product cutoff for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="matched peaks percentage cutoff for lbm-based annotation",
            display_name="Matched peaks percentage cutoff for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="minimum spectrum match for lbm-based annotation",
            display_name="Minimum spectrum match for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="total score cutoff for lbm-based annotation",
            display_name="Total score cutoff for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ms1 tolerance for lbm-based annotation",
            display_name="MS1 tolerance for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ms2 tolerance for lbm-based annotation",
            display_name="MS2 tolerance for LBM-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="use retention information for lbm-based annotation scoring",
            display_name="Use retention information for LBM-based annotation scoring",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="use retention information for lbm-based annotation filtering",
            display_name="Use retention information for LBM-based annotation filtering",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="use ccs for lbm-based annotation scoring",
            display_name="Use CCS for LBM-based annotation scoring",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="use ccs for lbm-based annotation filtering",
            display_name="Use CCS for LBM-based annotation filtering",
            kind=KeyKind.BOOL,
        ),
        # --- Text-based annotation ---
        KeySpec(
            canonical_key="rt tolerance for text-based annotation",
            display_name="RT tolerance for text-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ri tolerance for text-based annotation",
            display_name="RI tolerance for text-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ccs tolerance for text-based annotation",
            display_name="CCS tolerance for text-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="total score cutoff for text-based annotation",
            display_name="Total score cutoff for text-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="accurate ms1 tolerance for text-based annotation",
            display_name="Accurate MS1 tolerance for text-based annotation",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="use retention information for text-based annotation scoring",
            display_name="Use retention information for text-based annotation scoring",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="use retention information for text-based annotation filtering",
            display_name="Use retention information for text-based annotation filtering",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="use ccs for text-based annotation scoring",
            display_name="Use CCS for text-based annotation scoring",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="use ccs for text-based annotation filtering",
            display_name="Use CCS for text-based annotation filtering",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="only report top hit for text-based annotation",
            display_name="Only report top hit for text-based annotation",
            kind=KeyKind.BOOL,
        ),
        # --- Alignment ---
        KeySpec(
            canonical_key="alignment reference file id",
            display_name="Alignment reference file ID",
            kind=KeyKind.COUNT,
            min_value=0,
        ),
        KeySpec(
            canonical_key="retention time tolerance for alignment",
            display_name="Retention time tolerance for alignment",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="retention time factor for alignment",
            display_name="Retention time factor for alignment",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="spectrum similarity tolerance for alignment",
            display_name="Spectrum similarity tolerance for alignment",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            modes=NON_GCMS if is_dev else list(ALL_MODES),
            notes=(
                "In dev/master, GC-MS uses 'EI similarity tolerance for GC-MS alignment' instead."
                if is_dev
                else None
            ),
        ),
        KeySpec(
            canonical_key="spectrum similarity factor for alignment",
            display_name="Spectrum similarity factor for alignment",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            modes=NON_GCMS if is_dev else list(ALL_MODES),
            notes=(
                "In dev/master, GC-MS uses 'EI similarity factor for GC-MS alignment' instead."
                if is_dev
                else None
            ),
        ),
        KeySpec(
            canonical_key="ms1 tolerance for alignment",
            display_name="MS1 tolerance for alignment",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="ms1 factor for alignment",
            display_name="MS1 factor for alignment",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="force insert peaks in gap filling",
            display_name="Force insert peaks in gap filling",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="together with alignment",
            display_name="Together with alignment",
            kind=KeyKind.BOOL,
        ),
        # --- Automatic RT correction for alignment ---
        KeySpec(
            canonical_key="execute automatic rt correction for alignment",
            display_name="Execute automatic RT correction for alignment",
            kind=KeyKind.BOOL,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction reference file id",
            display_name="Automatic RT correction reference file ID",
            kind=KeyKind.COUNT,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction rt bin width",
            display_name="Automatic RT correction RT bin width",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            exclusive_min=True,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction match rt tolerance",
            display_name="Automatic RT correction match RT tolerance",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            exclusive_min=True,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction minimum anchors",
            display_name="Automatic RT correction minimum anchors",
            kind=KeyKind.COUNT,
            min_value=1,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction maximum anchors",
            display_name="Automatic RT correction maximum anchors",
            kind=KeyKind.COUNT,
            min_value=1,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction minimum sample coverage",
            display_name="Automatic RT correction minimum sample coverage",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            max_value=1.0,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction intensity quantile",
            display_name="Automatic RT correction intensity quantile",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            max_value=1.0,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction maximum peak width quantile",
            display_name="Automatic RT correction maximum peak width quantile",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            max_value=1.0,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction minimum signal to noise",
            display_name="Automatic RT correction minimum signal to noise",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction minimum gaussian similarity",
            display_name="Automatic RT correction minimum gaussian similarity",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            max_value=1.0,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction minimum ideal slope",
            display_name="Automatic RT correction minimum ideal slope",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            max_value=1.0,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction outlier mad threshold",
            display_name="Automatic RT correction outlier MAD threshold",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction reference centrality weight",
            display_name="Automatic RT correction reference centrality weight",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction interpolate blanks by analytical order",
            display_name="Automatic RT correction interpolate blanks by analytical order",
            kind=KeyKind.BOOL,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction local support rt window",
            display_name="Automatic RT correction local support RT window",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction anchor mode",
            display_name="Automatic RT correction anchor mode",
            kind=KeyKind.ENUM,
            enum=EnumSpec(
                values=["Automatic", "UserOnly", "Hybrid"],
                normalize_spaces_underscores=True,
            ),
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction anchor library file path",
            display_name="Automatic RT correction anchor library file path",
            kind=KeyKind.PATH,
            expected_extensions=[".txt", ".tsv", ".csv"],
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction anchor peak selection mode",
            display_name="Automatic RT correction anchor peak selection mode",
            kind=KeyKind.ENUM,
            enum=EnumSpec(values=["ClosestRt", "HighestIntensity", "Weighted"]),
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        KeySpec(
            canonical_key="automatic rt correction anchor peak selection rt weight",
            display_name="Automatic RT correction anchor peak selection RT weight",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            max_value=1.0,
            modes=rt_modes,
            not_applicable_modes=rt_na,
        ),
        # --- Filtering ---
        KeySpec(
            canonical_key="peak count filter",
            display_name="Peak count filter",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            max_value=100.0,
        ),
        KeySpec(
            canonical_key="n percent detected in one group",
            display_name="N percent detected in one group",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            max_value=100.0,
        ),
        KeySpec(
            canonical_key="remove feature based on peak height fold-change",
            display_name="Remove feature based on peak height fold-change",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="blank filtering",
            display_name="Blank filtering",
            kind=KeyKind.ENUM,
            enum=EnumSpec(
                values=["SampleMaxOverBlankAve", "SampleAveOverBlankAve"],
                accepts_numeric_enum=True,
            ),
        ),
        KeySpec(
            canonical_key="fold change for blank filtering",
            display_name="Fold change for blank filtering",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="sample max / blank average",
            display_name="Sample max / blank average",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="sample average / blank average",
            display_name="Sample average / blank average",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="keep reference matched metabolites",
            display_name="Keep reference matched metabolites",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="keep suggested metabolites",
            display_name="Keep suggested metabolites",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="keep removable features and assigned tag for checking",
            display_name="Keep removable features and assigned tag for checking",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="replace true zero values with 1/2 of minimum peak height over all samples",
            display_name="Replace true zero values with 1/2 of minimum peak height over all samples",
            kind=KeyKind.BOOL,
        ),
        # --- Retention time correction ---
        KeySpec(
            canonical_key="execute rt correction",
            display_name="Execute RT correction",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="rt correction with smoothing for rt diff",
            display_name="RT correction with smoothing for RT diff",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="user setting intercept",
            display_name="User setting intercept",
            kind=KeyKind.FLOAT,
        ),
        KeySpec(
            canonical_key="rt diff calc method",
            display_name="RT diff calc method",
            kind=KeyKind.ENUM,
            enum=EnumSpec(
                values=["SampleMinusSampleAverage", "SampleMinusReference"],
                silent_ignore_on_invalid=True,
            ),
        ),
        KeySpec(
            canonical_key="interpolation method",
            display_name="Interpolation method",
            kind=KeyKind.ENUM,
            enum=EnumSpec(values=["Linear"], silent_ignore_on_invalid=True),
        ),
        KeySpec(
            canonical_key="extrapolation method (begin)",
            display_name="Extrapolation method (begin)",
            kind=KeyKind.ENUM,
            enum=EnumSpec(
                values=["UserSetting", "FirstPoint", "LinearExtrapolation"],
                silent_ignore_on_invalid=True,
            ),
        ),
        KeySpec(
            canonical_key="extrapolation method (end)",
            display_name="Extrapolation method (end)",
            kind=KeyKind.ENUM,
            enum=EnumSpec(
                values=["LastPoint", "LinearExtrapolation"],
                silent_ignore_on_invalid=True,
            ),
        ),
        KeySpec(
            canonical_key="rt correction peak selection mode",
            display_name="RT correction peak selection mode",
            kind=KeyKind.ENUM,
            enum=EnumSpec(
                values=["ClosestRt", "HighestIntensity", "Weighted"],
                silent_ignore_on_invalid=True,
                accepts_numeric_enum=True,
            ),
        ),
        KeySpec(
            canonical_key="rt correction peak selection rt weight",
            display_name="RT correction peak selection RT weight",
            kind=KeyKind.FLOAT,
            min_value=0.0,
            max_value=1.0,
        ),
        # --- Isotope tracking & execution ---
        KeySpec(
            canonical_key="tracking isotope label",
            display_name="Tracking isotope label",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="set fully labeled reference file",
            display_name="Set fully labeled reference file",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="non labeled reference id",
            display_name="Non labeled reference ID",
            kind=KeyKind.COUNT,
            min_value=0,
        ),
        KeySpec(
            canonical_key="fully labeled reference id",
            display_name="Fully labeled reference ID",
            kind=KeyKind.COUNT,
            min_value=0,
        ),
        KeySpec(
            canonical_key="number of threads",
            display_name="Number of threads",
            kind=KeyKind.COUNT,
            min_value=1,
        ),
        KeySpec(
            canonical_key="isotope tracking dictionary id",
            display_name="Isotope tracking dictionary ID",
            kind=KeyKind.COUNT,
            min_value=0,
        ),
        # --- CorrDec ---
        KeySpec(
            canonical_key="corrdec execute",
            display_name="CorrDec execute",
            kind=KeyKind.BOOL,
        ),
        KeySpec(
            canonical_key="corrdec ms2 tolerance",
            display_name="CorrDec MS2 tolerance",
            kind=KeyKind.FLOAT,
            min_value=0.0,
        ),
        KeySpec(
            canonical_key="corrdec minimum ms2 peak height",
            display_name="CorrDec minimum MS2 peak height",
            kind=KeyKind.COUNT,
            min_value=0,
        ),
        KeySpec(
            canonical_key="corrdec minimum number of detected samples",
            display_name="CorrDec minimum number of detected samples",
            kind=KeyKind.COUNT,
            min_value=1,
        ),
        KeySpec(
            canonical_key="corrdec exclude highly correlated spots",
            display_name="CorrDec exclude highly correlated spots",
            kind=KeyKind.FLOAT,
        ),
        KeySpec(
            canonical_key="corrdec minimum correlation coefficient (ms2)",
            display_name="CorrDec minimum correlation coefficient (MS2)",
            kind=KeyKind.FLOAT,
        ),
        KeySpec(
            canonical_key="corrdec margin 1 (target precursor)",
            display_name="CorrDec margin 1 (target precursor)",
            kind=KeyKind.FLOAT,
        ),
        KeySpec(
            canonical_key="corrdec margin 2 (coeluted precursor)",
            display_name="CorrDec margin 2 (coeluted precursor)",
            kind=KeyKind.FLOAT,
        ),
        KeySpec(
            canonical_key="corrdec minimum detected rate",
            display_name="CorrDec minimum detected rate",
            kind=KeyKind.FLOAT,
        ),
        KeySpec(
            canonical_key="corrdec minimum ms2 relative intensity",
            display_name="CorrDec minimum MS2 relative intensity",
            kind=KeyKind.FLOAT,
        ),
        KeySpec(
            canonical_key="corrdec remove peaks larger than precursor",
            display_name="CorrDec remove peaks larger than precursor",
            kind=KeyKind.BOOL,
        ),
    ]

    # --- LC-MS console specific keys ---
    keys.extend(
        [
            KeySpec(
                canonical_key="msp annotator settings file path",
                display_name="MSP annotator settings file path",
                aliases=["msp annotation settings file path", "msp search settings file path"],
                kind=KeyKind.ANNOTATOR_TSV_PATH,
                modes=LCMS_ONLY,
                expected_extensions=[".tsv", ".txt"],
            ),
            KeySpec(
                canonical_key="text annotator settings file path",
                display_name="Text annotator settings file path",
                aliases=[
                    "text library annotator settings file path",
                    "text db annotator settings file path",
                    "text annotation settings file path",
                ],
                kind=KeyKind.ANNOTATOR_TSV_PATH,
                modes=LCMS_ONLY,
                expected_extensions=[".tsv", ".txt"],
            ),
            KeySpec(
                canonical_key="lbm annotator priority",
                display_name="LBM annotator priority",
                aliases=["lbm annotation priority"],
                kind=KeyKind.INT,
                modes=LCMS_ONLY,
            ),
            KeySpec(
                canonical_key="alignment light mode",
                display_name="Alignment light mode",
                aliases=["alignment light", "console alignment light mode"],
                kind=KeyKind.BOOL,
                modes=LCMS_ONLY,
            ),
            KeySpec(
                canonical_key="detailed alignment provenance",
                display_name="Detailed alignment provenance",
                aliases=["export detailed alignment provenance"],
                kind=KeyKind.BOOL,
                modes=LCMS_ONLY,
            ),
            KeySpec(
                canonical_key="export annotation candidates",
                display_name="Export annotation candidates",
                aliases=["annotation candidates"],
                kind=KeyKind.BOOL,
                modes=LCMS_ONLY,
            ),
            KeySpec(
                canonical_key="automatic rt correction preview only",
                display_name="Automatic RT correction preview only",
                kind=KeyKind.BOOL,
                modes=LCMS_ONLY,
                not_applicable_modes=NON_LCMS if is_dev else [],
                hard_stop_on_unusable=True,
                notes="An unusable value causes LcmsProcess to refuse the run.",
            ),
            KeySpec(
                canonical_key="lipid rt check",
                display_name="Lipid RT check",
                kind=KeyKind.AUTO_OR_BOOL,
                modes=LCMS_ONLY,
            ),
            KeySpec(
                canonical_key="lipid rt check operating point",
                display_name="Lipid RT check operating point",
                kind=KeyKind.ENUM,
                enum=EnumSpec(values=["Precision", "Balanced", "Recall", "Strict", "Default"]),
                modes=LCMS_ONLY,
            ),
            KeySpec(
                canonical_key="lipid rt check chromatography",
                display_name="Lipid RT check chromatography",
                kind=KeyKind.ENUM,
                enum=EnumSpec(values=["Auto", "RP", "HILIC", "ReversedPhase"]),
                modes=LCMS_ONLY,
            ),
            KeySpec(
                canonical_key="lipid rt check plausibility profile",
                display_name="Lipid RT check plausibility profile",
                kind=KeyKind.ENUM,
                enum=EnumSpec(values=["Standard", "Permissive", "Strict", "Auto", "Off"]),
                modes=LCMS_ONLY,
            ),
            KeySpec(
                canonical_key="lipid rt check class-level matches",
                display_name="Lipid RT check class-level matches",
                kind=KeyKind.ENUM,
                enum=EnumSpec(values=["Keep", "Flag", "Demote", "Ignore", "Auto"]),
                modes=LCMS_ONLY,
            ),
            KeySpec(
                canonical_key="lipid rt check minor duplicates",
                display_name="Lipid RT check minor duplicates",
                kind=KeyKind.ENUM,
                enum=EnumSpec(values=["Keep", "Flag", "Demote", "Suppress", "Ignore"]),
                modes=LCMS_ONLY,
            ),
            KeySpec(
                canonical_key="lipid rt check secondary-only features",
                display_name="Lipid RT check secondary-only features",
                kind=KeyKind.ENUM,
                enum=EnumSpec(values=["Keep", "Flag", "Demote", "Ignore"]),
                modes=LCMS_ONLY,
            ),
        ]
    )

    # --- GC-MS specific keys ---
    keys.extend(
        [
            KeySpec(
                canonical_key="ri dictionary file path",
                display_name="RI dictionary file path",
                aliases=[
                    "ri dictionary file paths",
                    "ri index file path",
                    "ri index file pathes",
                    "ri index file paths",
                ],
                kind=KeyKind.PATH,
                modes=GCMS_ONLY,
                expected_extensions=[".txt", ".tsv"],
            ),
            KeySpec(
                canonical_key="retention type",
                display_name="Retention type",
                kind=KeyKind.ENUM,
                enum=EnumSpec(values=["RT", "RI"], silent_ignore_on_invalid=True),
                modes=GCMS_ONLY,
            ),
            KeySpec(
                canonical_key="ri compound type",
                display_name="RI compound type",
                aliases=["ri compound"],
                kind=KeyKind.ENUM,
                enum=EnumSpec(values=["Fames", "Alkanes"], silent_ignore_on_invalid=True),
                modes=GCMS_ONLY,
            ),
            KeySpec(
                canonical_key="alignment index type",
                display_name="Alignment index type",
                kind=KeyKind.ENUM,
                enum=EnumSpec(
                    values=["RT", "RI"],
                    silent_ignore_on_invalid=not is_dev,
                ),
                modes=GCMS_ONLY,
            ),
            KeySpec(
                canonical_key="retention index tolerance for alignment",
                display_name="Retention index tolerance for alignment",
                aliases=["retention index alignment tolerance"],
                kind=KeyKind.FLOAT,
                min_value=0.0,
                modes=GCMS_ONLY,
            ),
            KeySpec(
                canonical_key="replace quant mass by user defined value",
                display_name="Replace quant mass by user defined value",
                kind=KeyKind.BOOL,
                modes=GCMS_ONLY,
            ),
            KeySpec(
                canonical_key="is quant mass based on base peak mz",
                display_name="Is quant mass based on base peak mz",
                kind=KeyKind.BOOL,
                modes=GCMS_ONLY,
            ),
        ]
    )

    # --- IM-MS & LC-IM-MS specific keys ---
    keys.extend(
        [
            KeySpec(
                canonical_key="drift time begin",
                display_name="Drift time begin",
                kind=KeyKind.FLOAT,
                min_value=0.0,
                modes=IM_MODES,
            ),
            KeySpec(
                canonical_key="drift time end",
                display_name="Drift time end",
                kind=KeyKind.FLOAT,
                min_value=0.0,
                modes=IM_MODES,
            ),
            KeySpec(
                canonical_key="drift time alignment tolerance",
                display_name="Drift time alignment tolerance",
                kind=KeyKind.FLOAT,
                min_value=0.0,
                modes=IM_MODES,
            ),
            KeySpec(
                canonical_key="drift time alignment factor",
                display_name="Drift time alignment factor",
                kind=KeyKind.FLOAT,
                min_value=0.0,
                modes=IM_MODES,
            ),
            KeySpec(
                canonical_key="ion mobility type",
                display_name="Ion mobility type",
                kind=KeyKind.ENUM,
                enum=EnumSpec(
                    values=["TIMS", "DTIMS", "TWIMS", "CCS"],
                    silent_ignore_on_invalid=not is_dev,
                ),
                modes=IM_MODES,
            ),
            KeySpec(
                canonical_key="accumulated rt range",
                display_name="Accumulated RT range",
                aliases=["accumulated rt ragne"],
                kind=KeyKind.FLOAT,
                min_value=0.0,
                modes=LCIMMS_ONLY,
            ),
            KeySpec(
                canonical_key="accumulate ms2 spectra",
                display_name="Accumulate MS2 spectra",
                kind=KeyKind.BOOL,
                modes=LCIMMS_ONLY,
            ),
        ]
    )

    # --- Extra keys added after MSDIAL-v5.5.261105 (master / dev) ---
    if is_dev:
        keys.extend(
            [
                KeySpec(
                    canonical_key="collision type",
                    display_name="Collision type",
                    kind=KeyKind.ENUM,
                    enum=EnumSpec(
                        values=["CID", "HCD", "EIEIO", "OAD", "EID"],
                        aliases={"ead": "EIEIO"},
                    ),
                ),
                KeySpec(
                    canonical_key="export as mztabm format",
                    display_name="Export as mztabM format",
                    kind=KeyKind.BOOL,
                ),
                KeySpec(
                    canonical_key="use reference matched peaks only for alignment",
                    display_name="Use reference matched peaks only for alignment",
                    kind=KeyKind.BOOL,
                    modes=["lcms", "gcms"],
                    notes="Overridden (not read) in dims, imms, and lcimms.",
                ),
                # LC-MS entropy cleanup & mass recalibration & mass accuracy previews
                KeySpec(
                    canonical_key="ms/ms entropy cleanup",
                    display_name="MS/MS entropy cleanup",
                    kind=KeyKind.BOOL,
                    modes=LCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="ms/ms maximum spectral entropy",
                    display_name="MS/MS maximum spectral entropy",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    exclusive_min=True,
                    modes=LCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="ms/ms entropy cleanup protected percent of base peak",
                    display_name="MS/MS entropy cleanup protected percent of base peak",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    max_value=100.0,
                    modes=LCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="mass recalibration",
                    display_name="Mass recalibration",
                    kind=KeyKind.BOOL,
                    modes=LCMS_ONLY,
                    hard_stop_on_unusable=True,
                ),
                KeySpec(
                    canonical_key="mass recalibration search window (ppm)",
                    display_name="Mass recalibration search window (ppm)",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    exclusive_min=True,
                    modes=LCMS_ONLY,
                    hard_stop_on_unusable=True,
                ),
                KeySpec(
                    canonical_key="mass recalibration minimum correction (ppm)",
                    display_name="Mass recalibration minimum correction (ppm)",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_ONLY,
                    hard_stop_on_unusable=True,
                ),
                KeySpec(
                    canonical_key="ms2 mass accuracy preview only",
                    display_name="MS2 mass accuracy preview only",
                    kind=KeyKind.BOOL,
                    modes=LCMS_ONLY,
                    hard_stop_on_unusable=True,
                ),
                KeySpec(
                    canonical_key="annotation mass accuracy preview only",
                    display_name="Annotation mass accuracy preview only",
                    kind=KeyKind.BOOL,
                    modes=LCMS_ONLY,
                    hard_stop_on_unusable=True,
                ),
                KeySpec(
                    canonical_key="annotation mass accuracy search window (ppm)",
                    display_name="Annotation mass accuracy search window (ppm)",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    exclusive_min=True,
                    modes=LCMS_ONLY,
                    hard_stop_on_unusable=True,
                ),
                # GC-MS alignment EI similarity & export matrix keys
                KeySpec(
                    canonical_key="ei similarity tolerance for gc-ms alignment",
                    display_name="EI similarity tolerance for GC-MS alignment",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=GCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="ei similarity factor for gc-ms alignment",
                    display_name="EI similarity factor for GC-MS alignment",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=GCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="join spots split by retention drift",
                    display_name="Join spots split by retention drift",
                    kind=KeyKind.BOOL,
                    modes=GCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="split spot join window",
                    display_name="Split spot join window",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=GCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="export folder path",
                    display_name="Export folder path",
                    kind=KeyKind.PATH,
                    modes=GCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="height matrix export",
                    display_name="Height matrix export",
                    kind=KeyKind.BOOL,
                    modes=GCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="peak area matrix export",
                    display_name="Peak area matrix export",
                    kind=KeyKind.BOOL,
                    modes=GCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="peak id matrix export",
                    display_name="Peak ID matrix export",
                    kind=KeyKind.BOOL,
                    modes=GCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="retention time matrix export",
                    display_name="Retention time matrix export",
                    kind=KeyKind.BOOL,
                    modes=GCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="mass matrix export",
                    display_name="Mass matrix export",
                    kind=KeyKind.BOOL,
                    modes=GCMS_ONLY,
                ),
                KeySpec(
                    canonical_key="sn matrix export",
                    display_name="SN matrix export",
                    kind=KeyKind.BOOL,
                    modes=GCMS_ONLY,
                ),
                # Generated lipid annotator keys (LC-MS + DIMS)
                KeySpec(
                    canonical_key="use generated lipid library",
                    display_name="Use generated lipid library",
                    aliases=["generated lipid annotation"],
                    kind=KeyKind.BOOL,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="generated lipid annotator priority",
                    display_name="Generated lipid annotator priority",
                    aliases=["generated lipid annotation priority"],
                    kind=KeyKind.INT,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="ms1 tolerance for generated lipid annotation",
                    display_name="MS1 tolerance for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="ms2 tolerance for generated lipid annotation",
                    display_name="MS2 tolerance for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="mass range begin for generated lipid annotation",
                    display_name="Mass range begin for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="mass range end for generated lipid annotation",
                    display_name="Mass range end for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="relative amplitude cutoff for generated lipid annotation",
                    display_name="Relative amplitude cutoff for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    max_value=100.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="absolute amplitude cutoff for generated lipid annotation",
                    display_name="Absolute amplitude cutoff for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="square root of weighted dot product cutoff for generated lipid annotation",
                    display_name="Square root of weighted dot product cutoff for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="square root of simple dot product cutoff for generated lipid annotation",
                    display_name="Square root of simple dot product cutoff for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="square root of reverse dot product cutoff for generated lipid annotation",
                    display_name="Square root of reverse dot product cutoff for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="matched peaks percentage cutoff for generated lipid annotation",
                    display_name="Matched peaks percentage cutoff for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="minimum spectrum match for generated lipid annotation",
                    display_name="Minimum spectrum match for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="total score cutoff for generated lipid annotation",
                    display_name="Total score cutoff for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="rt tolerance for generated lipid annotation",
                    display_name="RT tolerance for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="ccs tolerance for generated lipid annotation",
                    display_name="CCS tolerance for generated lipid annotation",
                    kind=KeyKind.FLOAT,
                    min_value=0.0,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="use retention information for generated lipid annotation scoring",
                    display_name="Use retention information for generated lipid annotation scoring",
                    kind=KeyKind.BOOL,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="use retention information for generated lipid annotation filtering",
                    display_name="Use retention information for generated lipid annotation filtering",
                    kind=KeyKind.BOOL,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="use ccs for generated lipid annotation scoring",
                    display_name="Use CCS for generated lipid annotation scoring",
                    kind=KeyKind.BOOL,
                    modes=LCMS_AND_DIMS,
                ),
                KeySpec(
                    canonical_key="use ccs for generated lipid annotation filtering",
                    display_name="Use CCS for generated lipid annotation filtering",
                    kind=KeyKind.BOOL,
                    modes=LCMS_AND_DIMS,
                ),
            ]
        )

    return keys


def _range_pairs(*, is_dev: bool) -> list[RangePairRule]:
    pairs = [
        RangePairRule(begin_key="retention time begin", end_key="retention time end"),
        RangePairRule(begin_key="ms1 mass range begin", end_key="ms1 mass range end"),
        RangePairRule(begin_key="ms2 mass range begin", end_key="ms2 mass range end"),
        RangePairRule(
            begin_key="mass range begin for msp-based annotation",
            end_key="mass range end for msp-based annotation",
        ),
        RangePairRule(
            begin_key="mass range begin for lbm-based annotation",
            end_key="mass range end for lbm-based annotation",
        ),
        RangePairRule(
            begin_key="drift time begin",
            end_key="drift time end",
            modes=IM_MODES,
        ),
        RangePairRule(
            begin_key="automatic rt correction minimum anchors",
            end_key="automatic rt correction maximum anchors",
            strict=False,
            modes=LCMS_ONLY if is_dev else list(ALL_MODES),
        ),
    ]
    if is_dev:
        pairs.append(
            RangePairRule(
                begin_key="mass range begin for generated lipid annotation",
                end_key="mass range end for generated lipid annotation",
                modes=LCMS_AND_DIMS,
            )
        )
    return pairs


def _known_noop_keys(*, is_dev: bool) -> list[KnownNoOpKey]:
    noops = [
        KnownNoOpKey(
            key="ionization",
            reason="Set automatically by MS-DIAL Console (EI for gcms, ESI for other modes); ignored in method files.",
        ),
        KnownNoOpKey(
            key="instrument type",
            reason="GUI metadata header; not read by MS-DIAL Console.",
        ),
        KnownNoOpKey(
            key="instrument",
            reason="GUI metadata header; not read by MS-DIAL Console.",
        ),
        KnownNoOpKey(
            key="authors",
            reason="GUI metadata header; not read by MS-DIAL Console.",
        ),
        KnownNoOpKey(
            key="license",
            reason="GUI metadata header; not read by MS-DIAL Console.",
        ),
        KnownNoOpKey(
            key="comment",
            reason="GUI metadata header; not read by MS-DIAL Console.",
        ),
        KnownNoOpKey(
            key="process option",
            reason="GUI-exported key; Console always runs peak detection and annotation and controls alignment via 'Together with alignment'.",
        ),
        KnownNoOpKey(
            key="only report top hit for lbm-based annotation",
            reason="GUI-exported key that MS-DIAL Console does not read.",
        ),
    ]
    if not is_dev:
        noops.append(
            KnownNoOpKey(
                key="export as mztabm format",
                reason="Not read in MS-DIAL 5.5.261105; mzTab-M is always written whenever alignment runs. (Supported in post-5.5.261105 dev builds.)",
            )
        )
    return noops


def build_v5_5_261105_schema() -> MethodSchema:
    return MethodSchema(
        schema_version="1.0.0",
        msdial_version="5.5.261105",
        source_ref="systemsomicslab/MsdialWorkbench@MSDIAL-v5.5.261105",
        features=VersionFeatures(
            csv_accepts_float_whole_order=False,
            csv_requires_positive_analytical_order=False,
            csv_refuses_order_problems_with_blank_interpolation=False,
            supports_not_applicable_and_overridden=False,
            reads_export_as_mztabm=False,
            ascii_method_modes=["lcms", "dims", "imms", "lcimms"],
        ),
        keys=_common_keys(is_dev=False),
        range_pairs=_range_pairs(is_dev=False),
        known_noop_keys=_known_noop_keys(is_dev=False),
    )


def build_dev_schema() -> MethodSchema:
    return MethodSchema(
        schema_version="1.0.0",
        msdial_version="dev",
        source_ref="systemsomicslab/MsdialWorkbench@master",
        features=VersionFeatures(
            csv_accepts_float_whole_order=True,
            csv_requires_positive_analytical_order=True,
            csv_refuses_order_problems_with_blank_interpolation=True,
            supports_not_applicable_and_overridden=True,
            reads_export_as_mztabm=True,
            ascii_method_modes=["lcms", "dims", "imms", "lcimms"],
        ),
        keys=_common_keys(is_dev=True),
        range_pairs=_range_pairs(is_dev=True),
        known_noop_keys=_known_noop_keys(is_dev=True),
    )


# Non-method-key switch cases in ConfigParser.cs (library_kind values & molecular networking keys)
_NON_METHOD_CASES = {
    # ReadLibraryKind (TSV column values, not method file keys)
    "acquired",
    "experimental",
    "measured",
    "msp",
    "predicted",
    "insilico",
    "computed",
    "generated",
    "predictedmsp",
    # ReadMoleculerNetworkingParameter (msn subcommand, separate reader)
    "mnprecursorwindow",
    "mnintensitypower",
    "mnrttolerance",
    "mnioncorrelationsimilaritycutoff",
    "mnspectrumsimilaritycutoff",
    "mnrelativeabundancecutoff",
    "mnmasstolerance",
    "minimumpeakmatch",
    "maxedgenumberpernode",
    "maxprecursordifference",
    "mnabsoluteabundancecutoff",
    "msmssimilaritycalc",
    "mnisexportioncorrelation",
}


def verify_against_cs(src_dir: Path, v55: MethodSchema, dev: MethodSchema) -> int:
    """Verify every method-file case label in downloaded C# parser files is in the schemas."""
    v55_lookup = v55.lookup_table()
    dev_lookup = dev.lookup_table()
    failures = 0

    v55_cs = src_dir / "v55_ConfigParser.cs"
    if v55_cs.exists():
        cases = set(re.findall(r'case\s+"([^"]+)"\s*:', v55_cs.read_text(encoding="utf-8")))
        missing = sorted(c for c in cases if c not in _NON_METHOD_CASES and c not in v55_lookup)
        if missing:
            print(f"[FAIL] v5.5.261105 schema missing {len(missing)} keys from v55_ConfigParser.cs:")
            for item in missing:
                print(f"  - {item}")
            failures += 1
        else:
            print(f"[OK] v5.5.261105 covers all {len(cases - _NON_METHOD_CASES)} method keys in v55_ConfigParser.cs")

    keys_cs = src_dir / "master_MethodParameterKeys.cs"
    reader_cs = src_dir / "master_MethodParameterReader.cs"
    master_cfg = src_dir / "master_ConfigParser.cs"
    if keys_cs.exists() and reader_cs.exists() and master_cfg.exists():
        const_map = dict(
            re.findall(
                r'public const string\s+([A-Za-z0-9_]+)\s*=\s*"([^"]+)"\s*;',
                keys_cs.read_text(encoding="utf-8"),
            )
        )
        master_cases: set[str] = set()
        for cs_file in (reader_cs, master_cfg):
            text = cs_file.read_text(encoding="utf-8")
            master_cases.update(re.findall(r'case\s+"([^"]+)"\s*:', text))
            for const_name in re.findall(r"case\s+MethodParameterKeys\.([A-Za-z0-9_]+)\s*:", text):
                if const_name in const_map:
                    master_cases.add(const_map[const_name])
        missing_dev = sorted(
            c for c in master_cases if c not in _NON_METHOD_CASES and c not in dev_lookup
        )
        if missing_dev:
            print(f"[FAIL] dev schema missing {len(missing_dev)} keys from master C# sources:")
            for item in missing_dev:
                print(f"  - {item}")
            failures += 1
        else:
            print(f"[OK] dev covers all {len(master_cases - _NON_METHOD_CASES)} method keys in master C# sources")

    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate and verify MS-DIAL 5 method schemas.")
    parser.add_argument(
        "--verify-src",
        type=Path,
        default=None,
        help="Optional directory with downloaded C# parser files to assert 100%% key coverage.",
    )
    args = parser.parse_args()

    v55 = build_v5_5_261105_schema()
    dev = build_dev_schema()

    SCHEMAS_DIR.mkdir(parents=True, exist_ok=True)
    v55_path = SCHEMAS_DIR / "v5_5_261105.json"
    dev_path = SCHEMAS_DIR / "dev.json"

    v55_path.write_text(v55.model_dump_json(indent=2) + "\n", encoding="utf-8")
    dev_path.write_text(dev.model_dump_json(indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {v55_path} ({len(v55.keys)} canonical keys)")
    print(f"Wrote {dev_path} ({len(dev.keys)} canonical keys)")

    if args.verify_src is not None:
        return 1 if verify_against_cs(args.verify_src, v55, dev) else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
