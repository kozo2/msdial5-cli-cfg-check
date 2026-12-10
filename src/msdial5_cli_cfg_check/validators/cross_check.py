"""Cross-file, CLI-context, and filesystem writability checks (XCHK001-XCHK006)."""

from __future__ import annotations

import os
from pathlib import Path

from ..diagnostics import Diagnostic, Severity
from ..schemas import DEFAULT_MSDIAL_VERSION, ProcessingMode, load_method_schema
from .input_csv import (
    SUPPORTED_RAW_FILE_EXTENSIONS,
    SUPPORTED_VENDOR_DIR_EXTENSIONS,
    CsvValidationContext,
)
from .method_file import MethodValidationContext

_MODE_TO_MACHINE_CATEGORY: dict[ProcessingMode, set[str]] = {
    "lcms": {"LCMS"},
    "gcms": {"GCMS"},
    "dims": {"IDIMS", "LCMS"},  # DIMS templates occasionally omit or use IDIMS
    "imms": {"IMMS", "IIMMS"},
    "lcimms": {"LCIMMS"},
}


def _nearest_existing_parent(path: Path) -> Path | None:
    cur = path
    while not cur.exists():
        if cur.parent == cur:
            return None
        cur = cur.parent
    return cur


def _is_dir_writable(directory: Path) -> bool:
    target = directory if directory.exists() else _nearest_existing_parent(directory)
    if target is None or not target.is_dir():
        return False
    return os.access(target, os.W_OK | os.X_OK)


def validate_cross_checks(
    *,
    mode: ProcessingMode,
    input_path: Path,
    csv_ctx: CsvValidationContext | None,
    method_ctx: MethodValidationContext,
    output_dir: Path | None = None,
    project: bool = False,
    target_mz: float | None = None,
    msdial_version: str = DEFAULT_MSDIAL_VERSION,
) -> list[Diagnostic]:
    """Validate interactions between CLI options, input data/CSV, method file, and filesystem."""
    schema = load_method_schema(msdial_version)
    diags: list[Diagnostic] = []
    method_str = str(method_ctx.method_path)
    input_str = str(input_path)

    # XCHK001: CLI mode vs Machine category in method file
    if method_ctx.machine_category is not None:
        expected = _MODE_TO_MACHINE_CATEGORY[mode]
        if method_ctx.machine_category not in expected:
            diags.append(
                Diagnostic(
                    code="XCHK001",
                    severity=Severity.ERROR,
                    file=method_str,
                    field="Machine category",
                    message=(
                        f"CLI mode '{mode}' conflicts with 'Machine category: {method_ctx.machine_category}' "
                        f"in method file (expected one of: {', '.join(sorted(expected))})."
                    ),
                    hint=f"Use a method file generated with `MSDIALCUI template {mode}` or fix 'Machine category'.",
                )
            )

    # XCHK006: Non-CSV input (-i folder or single raw file) & target_mz checks
    if target_mz is not None and target_mz <= 0:
        diags.append(
            Diagnostic(
                code="XCHK006",
                severity=Severity.ERROR,
                field="--target",
                message=f"Target m/z (-t) must be positive, got {target_mz}.",
                hint="Pass a positive precursor m/z to -t or omit -t.",
            )
        )

    raw_parent_dirs: set[Path] = set()

    if csv_ctx is None:
        # Folder or single raw file input
        if not input_path.exists():
            diags.append(
                Diagnostic(
                    code="XCHK006",
                    severity=Severity.ERROR,
                    file=input_str,
                    message=f"Input path does not exist: '{input_path}'.",
                    hint="Provide an existing raw-data folder, raw file, or .csv file to -i.",
                )
            )
        elif input_path.is_dir():
            ext = input_path.suffix.lower()
            if ext in SUPPORTED_VENDOR_DIR_EXTENSIONS:
                diags.append(
                    Diagnostic(
                        code="XCHK006",
                        severity=Severity.WARNING,
                        file=input_str,
                        message=(
                            f"Vendor directory '{input_path.name}' passed directly to -i. "
                            "MS-DIAL treats a directory passed to -i as a container folder and scans its top level."
                        ),
                        hint="To process a single .d or .raw vendor directory, list its path in an input CSV.",
                    )
                )
            else:
                found_raw: list[Path] = []
                for child in input_path.iterdir():
                    cext = child.suffix.lower()
                    if (child.is_dir() and cext in SUPPORTED_VENDOR_DIR_EXTENSIONS) or (
                        child.is_file() and cext in SUPPORTED_RAW_FILE_EXTENSIONS
                    ):
                        found_raw.append(child)
                if not found_raw:
                    diags.append(
                        Diagnostic(
                            code="XCHK006",
                            severity=Severity.ERROR,
                            file=input_str,
                            message=(
                                f"Input folder '{input_path}' contains no supported raw data files "
                                "or vendor directories (.d/.raw) at its top level."
                            ),
                            hint="Verify raw data files are directly inside the folder (MS-DIAL does not recurse) or use an input CSV.",
                        )
                    )
                else:
                    raw_parent_dirs.add(input_path.resolve())
                    exts = {p.suffix.lower() for p in found_raw}
                    if len(exts) > 1:
                        diags.append(
                            Diagnostic(
                                code="CSV022",
                                severity=Severity.WARNING,
                                file=input_str,
                                message=(
                                    f"Input folder mixes multiple raw data formats ({', '.join(sorted(exts))}). "
                                    "MS-DIAL prompts 'Y/N' on an interactive terminal."
                                ),
                                hint="Keep a single raw data format per run.",
                            )
                        )
        else:
            if input_path.suffix.lower() not in SUPPORTED_RAW_FILE_EXTENSIONS:
                diags.append(
                    Diagnostic(
                        code="XCHK006",
                        severity=Severity.ERROR,
                        file=input_str,
                        message=(
                            f"Input file '{input_path.name}' has unsupported extension "
                            f"'{input_path.suffix or '<none>'}'."
                        ),
                        hint="Pass a supported raw file, a raw-data folder, or a '.csv' analysis file list.",
                    )
                )
            else:
                raw_parent_dirs.add(input_path.resolve().parent)
    else:
        # CSV-specific cross checks
        n_rows = len(csv_ctx.rows)
        for row in csv_ctx.rows:
            if row.resolved_path is not None and row.resolved_path.exists():
                raw_parent_dirs.add(row.resolved_path.parent)

        # XCHK002: Method Acquisition type (SWATH/AIF) overridden silently to DDA by CSV missing/blank column
        if (
            method_ctx.acquisition_type in {"SWATH", "AIF"}
            and csv_ctx.any_missing_acquisition_type
        ):
            reason = (
                "omits the 'acquisition_type' column"
                if not csv_ctx.has_acquisition_type_column
                else "has empty 'acquisition_type' cell(s)"
            )
            diags.append(
                Diagnostic(
                    code="XCHK002",
                    severity=Severity.WARNING,
                    file=input_str,
                    field="acquisition_type",
                    message=(
                        f"Method file sets 'Acquisition type: {method_ctx.acquisition_type}', "
                        f"but the input CSV {reason}. With CSV input, MS-DIAL ignores the method's "
                        "Acquisition type and silently uses 'DDA' for missing/empty cells."
                    ),
                    hint=f"Populate 'acquisition_type' with '{method_ctx.acquisition_type}' on every DIA row in the CSV.",
                )
            )

        # XCHK003: Blank filtering enabled in method file, but CSV lacks Blank or Sample rows
        if method_ctx.blank_filtering_enabled and n_rows > 0:
            file_types = {row.file_type for row in csv_ctx.rows}
            if "Blank" not in file_types:
                diags.append(
                    Diagnostic(
                        code="XCHK003",
                        severity=Severity.WARNING,
                        file=input_str,
                        field="file_type",
                        message=(
                            "Method file enables blank filtering ('Remove feature based on peak height fold-change: True'), "
                            "but the input CSV has no rows with file_type='Blank'."
                        ),
                        hint="Mark blank injections as 'Blank' in file_type or disable blank filtering.",
                    )
                )
            if "Sample" not in file_types:
                diags.append(
                    Diagnostic(
                        code="XCHK003",
                        severity=Severity.WARNING,
                        file=input_str,
                        field="file_type",
                        message=(
                            "Method file enables blank filtering, but the input CSV has no rows with file_type='Sample' "
                            "(blank filtering compares only Sample files with Blank files)."
                        ),
                        hint="Verify sample rows are labeled 'Sample' in file_type.",
                    )
                )

        # XCHK004: Reference file IDs in bounds (0 .. N-1)
        if n_rows > 0:
            ref_checks: list[tuple[str, int | None, bool]] = [
                ("Alignment reference file ID", method_ctx.alignment_reference_file_id, False),
                (
                    "Automatic RT correction reference file ID",
                    method_ctx.auto_rt_reference_file_id,
                    True,  # -1 means auto-select
                ),
                ("Non labeled reference ID", method_ctx.non_labeled_reference_id, False),
                ("Fully labeled reference ID", method_ctx.fully_labeled_reference_id, False),
            ]
            for key_label, ref_id, allow_minus_one in ref_checks:
                if ref_id is None:
                    continue
                if allow_minus_one and ref_id == -1:
                    continue
                if ref_id < 0 or ref_id >= n_rows:
                    diags.append(
                        Diagnostic(
                            code="XCHK004",
                            severity=Severity.ERROR,
                            file=method_str,
                            field=key_label,
                            message=(
                                f"'{key_label}: {ref_id}' is out of range for the {n_rows} file(s) "
                                f"in the input CSV (valid 0-based IDs: 0..{n_rows - 1})."
                            ),
                            hint=f"Set '{key_label}' to an index between 0 and {n_rows - 1}"
                            + (" (or -1 for automatic selection)." if allow_minus_one else "."),
                        )
                    )

        # dev profile: orderProblems + Automatic RT correction blank interpolation refuses the run
        if (
            schema.features.csv_refuses_order_problems_with_blank_interpolation
            and method_ctx.interpolate_blanks_by_analytical_order
            and csv_ctx.order_problems
        ):
            diags.append(
                Diagnostic(
                    code="CSV018",
                    severity=Severity.ERROR,
                    file=input_str,
                    field="analytical_order",
                    message=(
                        "Invalid batch_order/analytical_order values in CSV combined with "
                        "'Automatic RT correction interpolate blanks by analytical order: True' "
                        f"causes MS-DIAL {schema.msdial_version} to refuse the run "
                        f"({'; '.join(csv_ctx.order_problems[:3])})."
                    ),
                    hint="Fix all batch_order and analytical_order values to valid positive integers.",
                )
            )

    # XCHK005: Output path & directory writability checks
    if output_dir is not None:
        if output_dir.exists() and output_dir.is_file():
            diags.append(
                Diagnostic(
                    code="XCHK005",
                    severity=Severity.ERROR,
                    file=str(output_dir),
                    field="--output",
                    message=f"Output path '{output_dir}' is an existing regular file, not a directory.",
                    hint="Pass a directory path to -o.",
                )
            )
        elif not _is_dir_writable(output_dir):
            diags.append(
                Diagnostic(
                    code="XCHK005",
                    severity=Severity.ERROR,
                    file=str(output_dir),
                    field="--output",
                    message=f"Output directory '{output_dir}' is not writable.",
                    hint="Check directory permissions or choose a writable output directory.",
                )
            )

    # Raw data directories must be writable (MS-DIAL writes .dcl/.pai2/_tags.xml/.arf2 beside raw data)
    for raw_dir in sorted(raw_parent_dirs):
        if not _is_dir_writable(raw_dir):
            diags.append(
                Diagnostic(
                    code="XCHK005",
                    severity=Severity.ERROR,
                    file=str(raw_dir),
                    message=(
                        f"Raw data directory '{raw_dir}' is not writable. "
                        "MS-DIAL writes intermediate files (.dcl, .pai2, .arf2) beside raw data regardless of -o."
                    ),
                    hint="Ensure write permissions on every folder containing raw data files.",
                )
            )

    # Method file directory writability (<method>.keys.json is written beside method file)
    method_dir = method_ctx.method_path.resolve().parent
    if not _is_dir_writable(method_dir):
        diags.append(
            Diagnostic(
                code="XCHK005",
                severity=Severity.WARNING,
                file=str(method_dir),
                message=(
                    f"Method file directory '{method_dir}' is not writable; "
                    "MS-DIAL will not be able to write the '<method>.keys.json' key record beside it."
                ),
                hint="Grant write access to the method file folder if you need the .keys.json audit file.",
            )
        )

    # Project (-p) directory writability (.mddata written in -i folder or CSV/file parent folder)
    if project and input_path.exists():
        proj_dir = input_path.resolve() if input_path.is_dir() else input_path.resolve().parent
        if not _is_dir_writable(proj_dir):
            diags.append(
                Diagnostic(
                    code="XCHK005",
                    severity=Severity.ERROR,
                    file=str(proj_dir),
                    field="--project",
                    message=(
                        f"Project data directory '{proj_dir}' is not writable. "
                        "With -p, MS-DIAL writes 'Project-<timestamp>.mddata' next to the -i input."
                    ),
                    hint="Grant write permissions to the input folder or omit -p.",
                )
            )

    return diags
