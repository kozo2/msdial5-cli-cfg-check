"""Validator for MS-DIAL 5 Console input CSV files (CSV001-CSV022)."""

from __future__ import annotations

import difflib
import math
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ..diagnostics import Diagnostic, Severity, ValidationReport
from ..parsers.csv_parser import RECOGNIZED_CSV_COLUMNS, ParsedCsv, parse_input_csv
from ..schemas import DEFAULT_MSDIAL_VERSION, load_method_schema

SUPPORTED_RAW_FILE_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".mzml",
        ".abf",
        ".cdf",
        ".raw",
        ".wiff",
        ".wiff2",
        ".ibf",
        ".iabf",
        ".lcd",
        ".qgd",
        ".mzxml",
        ".hmd",
        ".mzb",
        ".lrp",
        ".tdf",
        ".tsf",
    }
)
SUPPORTED_VENDOR_DIR_EXTENSIONS: frozenset[str] = frozenset({".d", ".raw"})

VALID_FILE_TYPES: dict[str, str] = {
    "sample": "Sample",
    "0": "Sample",
    "standard": "Standard",
    "1": "Standard",
    "qc": "QC",
    "2": "QC",
    "blank": "Blank",
    "3": "Blank",
}

VALID_ACQUISITION_TYPES: dict[str, str] = {
    "dda": "DDA",
    "0": "DDA",
    "swath": "SWATH",
    "1": "SWATH",
    "aif": "AIF",
    "2": "AIF",
}

_INT_RE = re.compile(r"^[+-]?\d+$")
_UNSAFE_FILENAME_CHARS = frozenset('/\\:*?"<>|,')
_UNSAFE_CLASS_CHARS = frozenset(',"|')


class ResolvedCsvRow(BaseModel):
    """Effective per-row values as MS-DIAL 5 will interpret them."""

    model_config = ConfigDict(extra="forbid")

    line_number: int
    data_index: int
    raw_file_path: str
    resolved_path: Path | None = None
    file_name: str
    file_type: str
    class_id: str
    acquisition_type: str
    acquisition_type_explicit: bool
    batch_order: int
    analytical_order: int
    factor: float


class CsvValidationContext(BaseModel):
    """Structured results from CSV validation used by cross-file checks."""

    model_config = ConfigDict(extra="forbid")

    csv_path: Path
    cwd: Path
    has_acquisition_type_column: bool = False
    any_missing_acquisition_type: bool = False
    order_problems: list[str] = Field(default_factory=list)
    rows: list[ResolvedCsvRow] = Field(default_factory=list)


def _try_parse_whole_number(text: str, *, allow_float_whole: bool) -> int | None:
    stripped = text.strip()
    if _INT_RE.match(stripped):
        val = int(stripped)
        if -(2**31) <= val <= 2**31 - 1:
            return val
        return None
    if allow_float_whole:
        try:
            real = float(stripped)
        except ValueError:
            return None
        if math.isfinite(real) and abs(real - round(real)) < 1e-9:
            rounded = round(real)
            if -(2**31) <= rounded <= 2**31 - 1:
                return rounded
    return None


def _is_supported_raw_target(path: Path) -> bool:
    ext = path.suffix.lower()
    if path.is_dir():
        return ext in SUPPORTED_VENDOR_DIR_EXTENSIONS
    return ext in SUPPORTED_RAW_FILE_EXTENSIONS


def validate_input_csv_with_context(
    csv_path: Path,
    *,
    cwd: Path | None = None,
    msdial_version: str = DEFAULT_MSDIAL_VERSION,
    together_with_alignment: bool = True,
) -> tuple[ValidationReport, CsvValidationContext]:
    """Validate an MS-DIAL 5 Console input CSV file and return report + context."""
    schema = load_method_schema(msdial_version)
    resolved_cwd = (cwd or Path.cwd()).resolve()
    csv_str = str(csv_path)
    diags: list[Diagnostic] = []
    ctx = CsvValidationContext(csv_path=csv_path, cwd=resolved_cwd)

    # CSV001: Extension must be .csv
    if csv_path.suffix.lower() != ".csv":
        diags.append(
            Diagnostic(
                code="CSV001",
                severity=Severity.ERROR,
                file=csv_str,
                message=(
                    f"Input CSV path '{csv_path.name}' does not end with '.csv'. "
                    "MS-DIAL treats non-.csv files passed to -i as raw MS data files."
                ),
                hint="Rename the input list to use the '.csv' extension.",
            )
        )

    parsed: ParsedCsv = parse_input_csv(csv_path)

    # CSV002: Non-ASCII without BOM
    if parsed.has_non_ascii_without_bom:
        diags.append(
            Diagnostic(
                code="CSV002",
                severity=Severity.ERROR,
                file=csv_str,
                message=(
                    "CSV contains non-ASCII bytes without a UTF-8 BOM. "
                    "MS-DIAL opens CSVs with Encoding.ASCII unless a BOM is present, "
                    "corrupting non-ASCII characters in paths and labels."
                ),
                hint="Re-save the CSV as UTF-8 with BOM (utf-8-sig) or use ASCII-only paths and labels.",
            )
        )

    # CSV004: Missing header altogether
    if parsed.header_line_number is None or parsed.raw_header_line is None:
        diags.append(
            Diagnostic(
                code="CSV004",
                severity=Severity.ERROR,
                file=csv_str,
                message="CSV has no header line (file is empty or contains only '#' comments).",
                hint="Add a comma-separated header line containing at least 'file_path'.",
            )
        )
        return ValidationReport(msdial_version=schema.msdial_version, diagnostics=diags), ctx

    # CSV003: Non-comma delimiter detection
    header_raw = parsed.raw_header_line
    comma_count = header_raw.count(",")
    semicolon_count = header_raw.count(";")
    tab_count = header_raw.count("\t")
    if comma_count == 0 and (semicolon_count > 0 or tab_count > 0):
        detected = "semicolon (';')" if semicolon_count >= tab_count else "tab ('\\t')"
        diags.append(
            Diagnostic(
                code="CSV003",
                severity=Severity.ERROR,
                file=csv_str,
                line=parsed.header_line_number,
                message=(
                    f"Header uses {detected} instead of commas. "
                    "MS-DIAL splits CSV lines strictly on ','."
                ),
                hint="Re-export the file as comma-delimited CSV (',' separator, '.' decimal point).",
            )
        )

    # CSV004: Missing required file_path column
    if parsed.column_indices.get("file_path", -1) < 0:
        diags.append(
            Diagnostic(
                code="CSV004",
                severity=Severity.ERROR,
                file=csv_str,
                line=parsed.header_line_number,
                field="file_path",
                message=(
                    "Missing required 'file_path' column in CSV header "
                    f"(found: {', '.join(parsed.normalized_headers)})."
                ),
                hint="Include a 'file_path' column in the first non-comment line.",
            )
        )

    # CSV006: Duplicate normalized headers
    for dup in parsed.duplicate_headers:
        diags.append(
            Diagnostic(
                code="CSV006",
                severity=Severity.WARNING,
                file=csv_str,
                line=parsed.header_line_number,
                field=dup,
                message=(
                    f"Duplicate normalized header column '{dup}'. "
                    "MS-DIAL uses IndexOf(), so only the first occurrence is read."
                ),
                hint="Remove or rename the duplicate column.",
            )
        )

    # CSV007: Quotes in header names
    for idx, raw_h in enumerate(parsed.raw_headers):
        if '"' in raw_h:
            diags.append(
                Diagnostic(
                    code="CSV007",
                    severity=Severity.WARNING,
                    file=csv_str,
                    line=parsed.header_line_number,
                    field=parsed.normalized_headers[idx] or raw_h,
                    message=(
                        f"Header '{raw_h}' contains literal double quotes. "
                        "MS-DIAL does not strip quotes when matching CSV headers or values."
                    ),
                    hint="Save the CSV without quoting headers or cell values.",
                )
            )

    # CSV010: Extra columns that look like typos of recognized columns
    recognized_set = set(RECOGNIZED_CSV_COLUMNS)
    for norm_h in parsed.normalized_headers:
        if norm_h and norm_h not in recognized_set and norm_h != "included":
            matches = difflib.get_close_matches(norm_h, RECOGNIZED_CSV_COLUMNS, n=1, cutoff=0.72)
            if matches:
                diags.append(
                    Diagnostic(
                        code="CSV010",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=parsed.header_line_number,
                        field=norm_h,
                        message=(
                            f"Column '{norm_h}' is ignored by MS-DIAL; did you mean '{matches[0]}'?"
                        ),
                        hint=f"Rename column '{norm_h}' to '{matches[0]}' if you intended MS-DIAL to read it.",
                    )
                )

    ctx.has_acquisition_type_column = parsed.column_indices.get("acquisition_type", -1) >= 0
    if not ctx.has_acquisition_type_column:
        ctx.any_missing_acquisition_type = True

    expected_cols = len(parsed.raw_headers)
    file_name_lines: dict[str, list[int]] = {}
    file_path_lines: dict[str, list[int]] = {}
    analytical_order_lines: dict[int, list[int]] = {}
    class_file_types: dict[str, set[str]] = {}
    raw_extensions: set[str] = set()

    for row in parsed.rows:
        # CSV005: Blank line
        if row.is_blank:
            diags.append(
                Diagnostic(
                    code="CSV005",
                    severity=Severity.WARNING,
                    file=csv_str,
                    line=row.line_number,
                    message=(
                        "Blank line inside CSV. MS-DIAL does not skip empty lines and will fail "
                        "with an empty 'file_path' error."
                    ),
                    hint="Remove blank lines from the CSV.",
                )
            )
            continue

        # CSV008: Inconsistent column count
        if len(row.raw_fields) != expected_cols:
            diags.append(
                Diagnostic(
                    code="CSV008",
                    severity=Severity.WARNING,
                    file=csv_str,
                    line=row.line_number,
                    message=(
                        f"Row has {len(row.raw_fields)} comma-separated field(s), expected "
                        f"{expected_cols} (header count). An unescaped comma in a value will shift columns."
                    ),
                    hint="Avoid commas inside file paths or metadata values and keep column counts uniform.",
                )
            )

        # CSV007: Literal quotes or leading/trailing whitespace in recognized cells
        for col_name in RECOGNIZED_CSV_COLUMNS:
            cell_val: str | None = getattr(row, col_name)
            if cell_val is None or cell_val == "":
                continue
            if '"' in cell_val:
                diags.append(
                    Diagnostic(
                        code="CSV007",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field=col_name,
                        message=(
                            f"Value {cell_val!r} contains literal double quotes. "
                            "MS-DIAL keeps quotes as part of the value."
                        ),
                        hint="Remove surrounding or embedded double quotes.",
                    )
                )
            elif cell_val != cell_val.strip():
                diags.append(
                    Diagnostic(
                        code="CSV007",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field=col_name,
                        message=(
                            f"Value {cell_val!r} has leading or trailing whitespace. "
                            "MS-DIAL preserves spaces in CSV cells."
                        ),
                        hint="Remove padding spaces around commas in the CSV.",
                    )
                )

        # CSV009: Extra 'Included' column with FALSE
        if "included" in row.extra_values:
            inc_val = row.extra_values["included"].strip().lower()
            if inc_val in {"false", "0", "no", "f"}:
                diags.append(
                    Diagnostic(
                        code="CSV009",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field="Included",
                        message=(
                            f"'Included' is set to '{row.extra_values['included']}', but MS-DIAL "
                            "ignores the 'Included' column and will STILL process this row."
                        ),
                        hint="To exclude a measurement, remove its row or prepend '#' at column 0.",
                    )
                )

        # CSV011 & CSV012: file_path required and exists relative to cwd
        raw_fp = row.file_path
        resolved_fp: Path | None = None
        if raw_fp is None or raw_fp.strip() == "":
            diags.append(
                Diagnostic(
                    code="CSV011",
                    severity=Severity.ERROR,
                    file=csv_str,
                    line=row.line_number,
                    field="file_path",
                    message="Empty 'file_path' cell; MS-DIAL stops immediately when file_path is missing.",
                    hint="Provide a valid path to a raw data file or vendor directory (.d / .raw).",
                )
            )
            continue

        fp_obj = Path(raw_fp)
        resolved_fp = fp_obj if fp_obj.is_absolute() else (resolved_cwd / fp_obj).resolve()
        fp_key = str(resolved_fp).lower()
        file_path_lines.setdefault(fp_key, []).append(row.line_number)

        if not resolved_fp.exists():
            # Helpful check: did the user write a path relative to the CSV instead of cwd?
            csv_relative = (csv_path.resolve().parent / fp_obj).resolve()
            hint = (
                f"Path resolves relative to working directory '{resolved_cwd}' (where MSDIALCUI runs), "
                "not the CSV folder."
            )
            if not fp_obj.is_absolute() and csv_relative.exists():
                hint += (
                    f" Note: '{csv_relative}' exists relative to the CSV folder — "
                    "either run MSDIALCUI from that folder or update file_path."
                )
            diags.append(
                Diagnostic(
                    code="CSV012",
                    severity=Severity.ERROR,
                    file=csv_str,
                    line=row.line_number,
                    field="file_path",
                    message=f"Raw data path does not exist: '{raw_fp}' (resolved to '{resolved_fp}').",
                    hint=hint,
                )
            )
        elif not _is_supported_raw_target(resolved_fp):
            kind = "directory" if resolved_fp.is_dir() else "file"
            diags.append(
                Diagnostic(
                    code="CSV012",
                    severity=Severity.ERROR,
                    file=csv_str,
                    line=row.line_number,
                    field="file_path",
                    message=(
                        f"Unsupported raw data {kind} '{raw_fp}' (extension '{resolved_fp.suffix or '<none>'}')."
                    ),
                    hint="Point file_path to a supported raw file (.mzML, .abf, .wiff, .raw, .cdf, etc.) or vendor directory (.d, .raw).",
                )
            )
        else:
            raw_extensions.add(resolved_fp.suffix.lower())

        # CSV014 & CSV013: file_name
        if row.file_name is None:
            eff_file_name = Path(raw_fp).stem
        else:
            eff_file_name = row.file_name
            if eff_file_name == "":
                diags.append(
                    Diagnostic(
                        code="CSV014",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field="file_name",
                        message=(
                            "Explicitly empty 'file_name' cell stays empty (does NOT fall back to "
                            "raw filename stem), producing intermediate files named '_<timestamp>'."
                        ),
                        hint="Fill in a unique file_name or omit the file_name column.",
                    )
                )
            elif any(ch in _UNSAFE_FILENAME_CHARS for ch in eff_file_name):
                diags.append(
                    Diagnostic(
                        code="CSV014",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field="file_name",
                        message=(
                            f"file_name '{eff_file_name}' contains unsafe path/output characters "
                            "(such as /, \\, :, |, \", or ,)."
                        ),
                        hint="Use alphanumeric characters, underscores, hyphens, or dots for file_name.",
                    )
                )
        file_name_lines.setdefault(eff_file_name, []).append(row.line_number)

        # CSV015: file_type
        if row.file_type is None:
            eff_file_type = "Sample"
        else:
            ft_trimmed = row.file_type.strip().lower()
            if ft_trimmed in VALID_FILE_TYPES:
                eff_file_type = VALID_FILE_TYPES[ft_trimmed]
            elif _INT_RE.match(ft_trimmed):
                eff_file_type = row.file_type.strip()
                diags.append(
                    Diagnostic(
                        code="CSV015",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field="file_type",
                        message=(
                            f"Undefined integer code '{row.file_type}' for file_type. "
                            "C# Enum.TryParse accepts arbitrary integers, which can break blank filtering and exports."
                        ),
                        hint="Use one of: Sample (0), Standard (1), QC (2), or Blank (3).",
                    )
                )
            else:
                eff_file_type = "Sample"
                diags.append(
                    Diagnostic(
                        code="CSV015",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field="file_type",
                        message=(
                            f"Unrecognized or empty file_type {row.file_type!r}; "
                            "MS-DIAL silently defaults it to 'Sample'."
                        ),
                        hint="Use Sample, Standard, QC, or Blank (or 0, 1, 2, 3).",
                    )
                )

        # CSV014: class_id
        if row.class_id is None:
            eff_class_id = str(row.data_index)
        else:
            eff_class_id = row.class_id
            if eff_class_id == "":
                diags.append(
                    Diagnostic(
                        code="CSV014",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field="class_id",
                        message=(
                            "Explicitly empty 'class_id' cell stays empty (groups measurement under an unnamed class)."
                        ),
                        hint="Assign a non-empty class_id (e.g., Blank, QC, Ctrl_T0) or omit the class_id column.",
                    )
                )
            elif any(ch in _UNSAFE_CLASS_CHARS for ch in eff_class_id):
                diags.append(
                    Diagnostic(
                        code="CSV014",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field="class_id",
                        message=(
                            f"class_id '{eff_class_id}' contains problematic characters (',', '\"', or '|')."
                        ),
                        hint="Use underscores to separate factor levels and avoid commas, quotes, and '|'.",
                    )
                )
        class_file_types.setdefault(eff_class_id, set()).add(eff_file_type)

        # CSV016 & CSV017: acquisition_type
        acq_explicit = False
        if row.acquisition_type is None or row.acquisition_type == "":
            eff_acq = "DDA"
            ctx.any_missing_acquisition_type = True
        else:
            acq_trimmed = row.acquisition_type.strip().lower()
            if acq_trimmed in VALID_ACQUISITION_TYPES:
                eff_acq = VALID_ACQUISITION_TYPES[acq_trimmed]
                acq_explicit = True
            elif acq_trimmed in {"none", "3"}:
                eff_acq = "None"
                acq_explicit = True
                diags.append(
                    Diagnostic(
                        code="CSV016",
                        severity=Severity.ERROR,
                        file=csv_str,
                        line=row.line_number,
                        field="acquisition_type",
                        message=(
                            f"acquisition_type '{row.acquisition_type}' resolves to AcquisitionType.None, "
                            "which raises NotSupportedException during MS/MS precursor matching."
                        ),
                        hint="Set acquisition_type to DDA (0), SWATH (1), or AIF (2).",
                    )
                )
            elif _INT_RE.match(acq_trimmed):
                eff_acq = row.acquisition_type.strip()
                acq_explicit = True
                diags.append(
                    Diagnostic(
                        code="CSV016",
                        severity=Severity.ERROR,
                        file=csv_str,
                        line=row.line_number,
                        field="acquisition_type",
                        message=(
                            f"Undefined integer code '{row.acquisition_type}' for acquisition_type. "
                            "C# Enum.TryParse accepts it, causing NotSupportedException during MS/MS precursor matching."
                        ),
                        hint="Use DDA (0), SWATH (1), or AIF (2).",
                    )
                )
            elif acq_trimmed == "dia":
                eff_acq = "DDA"
                diags.append(
                    Diagnostic(
                        code="CSV017",
                        severity=Severity.ERROR,
                        file=csv_str,
                        line=row.line_number,
                        field="acquisition_type",
                        message=(
                            "acquisition_type 'DIA' is NOT recognized by MS-DIAL and silently selects 'DDA', "
                            "corrupting DIA MS/MS processing."
                        ),
                        hint="Replace 'DIA' with 'SWATH' (for windowed DIA) or 'AIF' (for all-ion fragmentation).",
                    )
                )
            else:
                eff_acq = "DDA"
                diags.append(
                    Diagnostic(
                        code="CSV017",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field="acquisition_type",
                        message=(
                            f"Unrecognized acquisition_type {row.acquisition_type!r}; "
                            "MS-DIAL silently defaults it to 'DDA'."
                        ),
                        hint="Use DDA (0), SWATH (1), or AIF (2) without quotes.",
                    )
                )

        # CSV018: batch_order & analytical_order
        allow_float_whole = schema.features.csv_accepts_float_whole_order
        if row.batch_order is None:
            eff_batch = 1
        else:
            parsed_batch = _try_parse_whole_number(
                row.batch_order, allow_float_whole=allow_float_whole
            )
            if parsed_batch is None:
                eff_batch = 1
                problem = f"line {row.line_number}: invalid batch_order {row.batch_order!r}"
                ctx.order_problems.append(problem)
                diags.append(
                    Diagnostic(
                        code="CSV018",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field="batch_order",
                        message=(
                            f"batch_order {row.batch_order!r} is not a valid integer for MS-DIAL "
                            f"{schema.msdial_version}; silently replaced with default 1."
                        ),
                        hint="Use a positive integer such as 1 (avoid decimals like '1.0' in v5.5.261105).",
                    )
                )
            else:
                eff_batch = parsed_batch
                if eff_batch <= 0:
                    diags.append(
                        Diagnostic(
                            code="CSV018",
                            severity=Severity.WARNING,
                            file=csv_str,
                            line=row.line_number,
                            field="batch_order",
                            message=f"batch_order is {eff_batch} (zero or negative); kept as entered.",
                            hint="Use a positive batch number starting at 1.",
                        )
                    )

        if row.analytical_order is None:
            eff_order = row.data_index + 1
        else:
            parsed_order = _try_parse_whole_number(
                row.analytical_order, allow_float_whole=allow_float_whole
            )
            if parsed_order is None:
                eff_order = row.data_index + 1
                problem = (
                    f"line {row.line_number}: invalid analytical_order {row.analytical_order!r}"
                )
                ctx.order_problems.append(problem)
                diags.append(
                    Diagnostic(
                        code="CSV018",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field="analytical_order",
                        message=(
                            f"analytical_order {row.analytical_order!r} is not a valid integer for MS-DIAL "
                            f"{schema.msdial_version}; silently replaced with row position {eff_order}."
                        ),
                        hint="Use a positive integer injection order (1, 2, 3, ...).",
                    )
                )
            elif parsed_order < 1:
                if schema.features.csv_requires_positive_analytical_order:
                    eff_order = row.data_index + 1
                    ctx.order_problems.append(
                        f"line {row.line_number}: analytical_order {parsed_order} < 1"
                    )
                    msg = (
                        f"analytical_order {parsed_order} is less than 1; MS-DIAL {schema.msdial_version} "
                        f"replaces it with row position {eff_order}."
                    )
                else:
                    eff_order = parsed_order
                    msg = (
                        f"analytical_order is {parsed_order} (<= 0); kept as entered in 5.5.261105 "
                        "but rejected in newer MS-DIAL builds."
                    )
                diags.append(
                    Diagnostic(
                        code="CSV018",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field="analytical_order",
                        message=msg,
                        hint="Use positive 1-based integers for analytical_order.",
                    )
                )
            else:
                eff_order = parsed_order
        analytical_order_lines.setdefault(eff_order, []).append(row.line_number)

        # CSV019: factor
        if row.factor is None:
            eff_factor = 1.0
        else:
            f_stripped = row.factor.strip()
            try:
                f_val = float(f_stripped)
                if not math.isfinite(f_val):
                    raise ValueError("non-finite")
            except ValueError:
                eff_factor = 1.0
                diags.append(
                    Diagnostic(
                        code="CSV019",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=row.line_number,
                        field="factor",
                        message=(
                            f"Unreadable dilution factor {row.factor!r}; MS-DIAL silently defaults it to 1.0."
                        ),
                        hint="Use a positive number with '.' as decimal separator (e.g., 1 or 2.5).",
                    )
                )
            else:
                eff_factor = f_val
                if eff_factor <= 0:
                    diags.append(
                        Diagnostic(
                            code="CSV019",
                            severity=Severity.WARNING,
                            file=csv_str,
                            line=row.line_number,
                            field="factor",
                            message=f"Dilution factor is {eff_factor} (<= 0).",
                            hint="Set factor to a positive dilution multiplier (default 1.0).",
                        )
                    )

        ctx.rows.append(
            ResolvedCsvRow(
                line_number=row.line_number,
                data_index=row.data_index,
                raw_file_path=raw_fp,
                resolved_path=resolved_fp,
                file_name=eff_file_name,
                file_type=eff_file_type,
                class_id=eff_class_id,
                acquisition_type=eff_acq,
                acquisition_type_explicit=acq_explicit,
                batch_order=eff_batch,
                analytical_order=eff_order,
                factor=eff_factor,
            )
        )

    # Empty data rows check
    if not ctx.rows and parsed.column_indices.get("file_path", -1) >= 0:
        diags.append(
            Diagnostic(
                code="CSV011",
                severity=Severity.ERROR,
                file=csv_str,
                message="CSV contains no valid measurement rows.",
                hint="Add at least one measurement row with a valid file_path.",
            )
        )

    # CSV013: Duplicate file_name across rows
    for fname, lines in file_name_lines.items():
        if len(lines) > 1:
            sev = Severity.ERROR if together_with_alignment else Severity.WARNING
            impact = (
                "causes alignment export to fail"
                if together_with_alignment
                else "overwrites per-file outputs and shared-folder intermediates"
            )
            diags.append(
                Diagnostic(
                    code="CSV013",
                    severity=sev,
                    file=csv_str,
                    line=lines[1],
                    field="file_name",
                    message=(
                        f"Duplicate file_name '{fname}' on lines {', '.join(map(str, lines))}; "
                        f"{impact}."
                    ),
                    hint="Assign a unique file_name to every measurement row.",
                )
            )

    # CSV021: Duplicate file_path across rows
    for fpath_key, lines in file_path_lines.items():
        if len(lines) > 1:
            diags.append(
                Diagnostic(
                    code="CSV021",
                    severity=Severity.WARNING,
                    file=csv_str,
                    line=lines[1],
                    field="file_path",
                    message=(
                        f"Duplicate file_path '{fpath_key}' listed on lines {', '.join(map(str, lines))}."
                    ),
                    hint="Verify whether the same raw measurement was listed twice unintentionally.",
                )
            )

    # CSV018 (duplicates): Duplicate analytical_order across rows
    if parsed.column_indices.get("analytical_order", -1) >= 0:
        for order_val, lines in analytical_order_lines.items():
            if len(lines) > 1:
                diags.append(
                    Diagnostic(
                        code="CSV018",
                        severity=Severity.WARNING,
                        file=csv_str,
                        line=lines[1],
                        field="analytical_order",
                        message=(
                            f"Duplicate analytical_order '{order_val}' on lines {', '.join(map(str, lines))}."
                        ),
                        hint="Assign each injection a distinct analytical_order.",
                    )
                )

    # CSV020: Blank or QC shares class_id with Sample
    for cls_id, types in class_file_types.items():
        if "Sample" in types and ("Blank" in types or "QC" in types):
            mixed = ", ".join(sorted(types))
            diags.append(
                Diagnostic(
                    code="CSV020",
                    severity=Severity.WARNING,
                    file=csv_str,
                    field="class_id",
                    message=(
                        f"class_id '{cls_id}' mixes Sample with Blank/QC rows ({mixed}). "
                        "mzTab-M study_variable means average across all files in a class regardless of file_type."
                    ),
                    hint="Give Blank and QC measurements their own class_id (e.g., 'Blank', 'QC').",
                )
            )

    # CSV022: Mixed raw data formats
    if len(raw_extensions) > 1:
        exts_str = ", ".join(sorted(raw_extensions))
        diags.append(
            Diagnostic(
                code="CSV022",
                severity=Severity.WARNING,
                file=csv_str,
                field="file_path",
                message=(
                    f"Input mixes multiple raw data formats ({exts_str}). "
                    "On an interactive terminal MS-DIAL prompts 'Y/N' and pauses; in redirected pipelines it logs a warning."
                ),
                hint="Use a single raw data format per run if unattended execution is required.",
            )
        )

    return ValidationReport(msdial_version=schema.msdial_version, diagnostics=diags), ctx
