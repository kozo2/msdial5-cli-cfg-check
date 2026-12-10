"""Validator for LC-MS MSP and Text annotator settings TSV files (ANN001-ANN006)."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Literal

from ..diagnostics import Diagnostic, Severity
from ..parsers.annotator_tsv_parser import normalize_tsv_header, parse_annotator_tsv

AnnotatorKind = Literal["msp", "text"]

_MSP_PATH_ALIASES = ("mspfilepath", "mspfile", "filepath", "path")
_TEXT_PATH_ALIASES = ("textdbfilepath", "textlibraryfilepath", "textfilepath", "filepath", "path")

_VALID_LIBRARY_KINDS = frozenset(
    {
        "predicted",
        "insilico",
        "computed",
        "generated",
        "predictedmsp",
        "acquired",
        "experimental",
        "measured",
        "msp",
    }
)
_PREDICTED_KINDS = frozenset({"predicted", "insilico", "computed", "generated", "predictedmsp"})

_FLOAT_COLUMN_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("mass_range_begin", ("massrangebegin", "massbegin")),
    ("mass_range_end", ("massrangeend", "massend")),
    ("rt_tolerance", ("rttolerance", "retentiontimetolerance")),
    ("ri_tolerance", ("ritolerance", "retentionindextolerance")),
    ("ccs_tolerance", ("ccstolerance",)),
    ("ms1_tolerance", ("ms1tolerance", "accuratems1tolerance")),
    ("ms2_tolerance", ("ms2tolerance",)),
    ("relative_amplitude_cutoff", ("relativeamplitudecutoff", "relativeampcutoff")),
    ("absolute_amplitude_cutoff", ("absoluteamplitudecutoff", "absoluteampcutoff")),
    ("weighted_dot_product_cutoff", ("weighteddotproductcutoff",)),
    ("simple_dot_product_cutoff", ("simpledotproductcutoff",)),
    ("reverse_dot_product_cutoff", ("reversedotproductcutoff",)),
    ("matched_peaks_percentage_cutoff", ("matchedpeakspercentagecutoff", "matchedpeakpercentagecutoff")),
    ("minimum_spectrum_match", ("minimumspectrummatch", "minimumpeakmatch")),
    ("total_score_cutoff", ("totalscorecutoff",)),
)

_BOOL_COLUMN_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "use_retention_information_for_scoring",
        ("useretentioninformationforscoring", "useretentiontimeforscoring", "usertscoring", "usertimescoring"),
    ),
    (
        "use_retention_information_for_filtering",
        (
            "useretentioninformationforfiltering",
            "useretentiontimeforfiltering",
            "usertfiltering",
            "usetimefiltering",
        ),
    ),
    ("use_ccs_for_scoring", ("useccsforscoring", "useccsscoring")),
    ("use_ccs_for_filtering", ("useccsforfiltering", "useccsfiltering")),
)


def _first_field(fields: dict[str, str], aliases: tuple[str, ...]) -> str:
    for alias in aliases:
        if alias in fields:
            return fields[alias]
    return ""


def validate_annotator_tsv(
    tsv_path: Path,
    *,
    kind: AnnotatorKind,
    method_file: str,
    method_line: int,
    method_key: str,
) -> list[Diagnostic]:
    """Validate an LC-MS MSP or Text annotator settings TSV referenced by a method file."""
    diags: list[Diagnostic] = []
    label = "MSP" if kind == "msp" else "Text"

    # ANN001: Must exist (resolved strictly relative to method file directory, NO CWD fallback)
    if not tsv_path.exists():
        diags.append(
            Diagnostic(
                code="ANN001",
                severity=Severity.ERROR,
                file=method_file,
                line=method_line,
                field=method_key,
                message=(
                    f"{label} annotator settings TSV was not found at '{tsv_path}'. "
                    "Relative paths for annotator settings are resolved strictly from the method file's folder."
                ),
                hint="Ensure the TSV exists at that path relative to the method file or use an absolute path.",
            )
        )
        return diags

    if tsv_path.is_dir():
        diags.append(
            Diagnostic(
                code="ANN001",
                severity=Severity.ERROR,
                file=method_file,
                line=method_line,
                field=method_key,
                message=f"{label} annotator settings path '{tsv_path}' is a directory, not a TSV file.",
                hint="Point to a tab-separated settings file.",
            )
        )
        return diags

    parsed = parse_annotator_tsv(tsv_path)
    tsv_str = str(tsv_path)

    # ANN002: Non-ASCII without BOM (ConfigParser uses Encoding.ASCII)
    if parsed.has_non_ascii_without_bom:
        diags.append(
            Diagnostic(
                code="ANN002",
                severity=Severity.ERROR,
                file=tsv_str,
                message=(
                    f"{label} annotator settings TSV contains non-ASCII bytes without a BOM. "
                    "MS-DIAL reads this file with Encoding.ASCII unless a BOM is present."
                ),
                hint="Save the TSV as UTF-8 with BOM (utf-8-sig) or use ASCII-only characters.",
            )
        )

    if parsed.header_line_number is None:
        diags.append(
            Diagnostic(
                code="ANN002",
                severity=Severity.ERROR,
                file=tsv_str,
                message=f"{label} annotator settings TSV is empty or contains only comments.",
                hint="Add a tab-separated header and at least one annotator row.",
            )
        )
        return diags

    path_aliases = _MSP_PATH_ALIASES if kind == "msp" else _TEXT_PATH_ALIASES
    required_col_name = "msp_file_path" if kind == "msp" else "text_db_file_path"
    if not any(alias in parsed.normalized_headers for alias in path_aliases):
        diags.append(
            Diagnostic(
                code="ANN002",
                severity=Severity.ERROR,
                file=tsv_str,
                line=parsed.header_line_number,
                field=required_col_name,
                message=(
                    f"{label} annotator settings TSV is missing required '{required_col_name}' column "
                    "(verify columns are tab-separated)."
                ),
                hint=f"Include a tab-separated '{required_col_name}' column in the header.",
            )
        )
        return diags

    base_dir = tsv_path.resolve().parent
    seen_ids: dict[str, int] = {}
    msp_library_kinds: dict[str, tuple[str, int]] = {}
    valid_row_count = 0

    for row in parsed.rows:
        raw_lib_path = _first_field(row.fields_by_header, path_aliases)
        if not raw_lib_path:
            continue
        valid_row_count += 1

        lib_path = Path(raw_lib_path)
        resolved_lib = lib_path if lib_path.is_absolute() else (base_dir / lib_path).resolve()

        # ANN004: Library file exists and is non-empty
        if not resolved_lib.exists() or resolved_lib.is_dir():
            diags.append(
                Diagnostic(
                    code="ANN004",
                    severity=Severity.ERROR,
                    file=tsv_str,
                    line=row.line_number,
                    field=required_col_name,
                    message=(
                        f"{label} library file not found: '{raw_lib_path}' "
                        f"(resolved relative to TSV folder as '{resolved_lib}')."
                    ),
                    hint="Verify the library path relative to the annotator TSV directory.",
                )
            )
        elif resolved_lib.stat().st_size == 0:
            diags.append(
                Diagnostic(
                    code="ANN004",
                    severity=Severity.WARNING,
                    file=tsv_str,
                    line=row.line_number,
                    field=required_col_name,
                    message=f"{label} library file '{resolved_lib}' is empty (0 bytes).",
                    hint="Confirm the library file was downloaded/exported completely.",
                )
            )

        # ANN005: Duplicate annotator_id
        annotator_id = _first_field(row.fields_by_header, ("annotatorid", "id", "name"))
        if not annotator_id:
            prefix = "MspDB" if kind == "msp" else "TextDB"
            annotator_id = f"{prefix}_{valid_row_count}"
        id_key = annotator_id.lower()
        if id_key in seen_ids:
            diags.append(
                Diagnostic(
                    code="ANN005",
                    severity=Severity.WARNING,
                    file=tsv_str,
                    line=row.line_number,
                    field="annotator_id",
                    message=(
                        f"Duplicate {label} annotator_id '{annotator_id}' (first seen on line "
                        f"{seen_ids[id_key]}); MS-DIAL silently skips duplicate annotator rows."
                    ),
                    hint="Give every row a unique annotator_id.",
                )
            )
            continue
        seen_ids[id_key] = row.line_number

        # ANN006: priority must be int if set
        prio_text = _first_field(row.fields_by_header, ("priority",))
        if prio_text:
            try:
                int(prio_text)
            except ValueError:
                diags.append(
                    Diagnostic(
                        code="ANN006",
                        severity=Severity.WARNING,
                        file=tsv_str,
                        line=row.line_number,
                        field="priority",
                        message=f"Invalid integer priority '{prio_text}'; MS-DIAL uses row index instead.",
                        hint="Set priority to a whole integer (e.g., 1, 2, 3).",
                    )
                )

        # MSP-only columns: target_omics, library_kind, suggestions
        if kind == "msp":
            omics_text = _first_field(row.fields_by_header, ("targetomics", "annotationmode", "omics"))
            if omics_text and omics_text.lower() not in {"metabolomics", "lipidomics"}:
                diags.append(
                    Diagnostic(
                        code="ANN006",
                        severity=Severity.WARNING,
                        file=tsv_str,
                        line=row.line_number,
                        field="target_omics",
                        message=(
                            f"Unknown target_omics '{omics_text}' for annotator '{annotator_id}'; "
                            "MS-DIAL falls back to the project Target omics setting."
                        ),
                        hint="Use 'Metabolomics' or 'Lipidomics' (or leave blank).",
                    )
                )

            lib_kind_raw = _first_field(
                row.fields_by_header, ("librarykind", "librarytype", "spectrasource", "mspkind")
            )
            if lib_kind_raw:
                norm_lk = normalize_tsv_header(lib_kind_raw)
                if norm_lk not in _VALID_LIBRARY_KINDS:
                    diags.append(
                        Diagnostic(
                            code="ANN006",
                            severity=Severity.WARNING,
                            file=tsv_str,
                            line=row.line_number,
                            field="library_kind",
                            message=(
                                f"Unknown library_kind '{lib_kind_raw}' for annotator '{annotator_id}'; "
                                "MS-DIAL treats it as 'acquired'."
                            ),
                            hint="Use 'acquired' (experimental) or 'predicted' (in-silico).",
                        )
                    )
                    eff_kind = "acquired"
                else:
                    eff_kind = "predicted" if norm_lk in _PREDICTED_KINDS else "acquired"
            else:
                eff_kind = "acquired"

            lib_key = str(resolved_lib).lower()
            if lib_key in msp_library_kinds:
                prev_kind, prev_line = msp_library_kinds[lib_key]
                if prev_kind != eff_kind:
                    diags.append(
                        Diagnostic(
                            code="ANN005",
                            severity=Severity.WARNING,
                            file=tsv_str,
                            line=row.line_number,
                            field="library_kind",
                            message=(
                                f"Annotators over '{resolved_lib.name}' disagree on library_kind "
                                f"('{prev_kind}' on line {prev_line} vs '{eff_kind}' on line {row.line_number}); "
                                f"MS-DIAL uses '{prev_kind}'."
                            ),
                            hint="Use the same library_kind for all rows pointing to the same MSP file.",
                        )
                    )
            else:
                msp_library_kinds[lib_key] = (eff_kind, row.line_number)

            # ANN003: suggestions hard stop!
            sugg_text = _first_field(row.fields_by_header, ("suggestions", "annotationsuggestions"))
            if sugg_text and sugg_text.lower() not in {"true", "false"}:
                diags.append(
                    Diagnostic(
                        code="ANN003",
                        severity=Severity.ERROR,
                        file=tsv_str,
                        line=row.line_number,
                        field="suggestions",
                        message=(
                            f"Invalid suggestions value '{sugg_text}' for annotator '{annotator_id}'. "
                            "MS-DIAL refuses the run (FormatException) on anything other than 'true', 'false', or blank."
                        ),
                        hint="Set suggestions to 'true', 'false', or leave blank (defaults to true).",
                    )
                )

        # ANN006: Float search parameter overrides (invariant dot only)
        for col_label, aliases in _FLOAT_COLUMN_GROUPS:
            val_text = _first_field(row.fields_by_header, aliases)
            if not val_text:
                continue
            try:
                fval = float(val_text)
                if not math.isfinite(fval):
                    raise ValueError("non-finite")
            except ValueError:
                diags.append(
                    Diagnostic(
                        code="ANN006",
                        severity=Severity.WARNING,
                        file=tsv_str,
                        line=row.line_number,
                        field=col_label,
                        message=(
                            f"Value '{val_text}' for '{col_label}' is not a valid '.'-decimal number; "
                            "MS-DIAL keeps the method default."
                        ),
                        hint="Use a numeric value with '.' as decimal separator.",
                    )
                )

        # ANN006: Bool search parameter overrides
        for col_label, aliases in _BOOL_COLUMN_GROUPS:
            val_text = _first_field(row.fields_by_header, aliases)
            if not val_text:
                continue
            if val_text.lower() not in {"true", "false", "1", "0"}:
                diags.append(
                    Diagnostic(
                        code="ANN006",
                        severity=Severity.WARNING,
                        file=tsv_str,
                        line=row.line_number,
                        field=col_label,
                        message=(
                            f"Value '{val_text}' for '{col_label}' is not a valid boolean (true/false/1/0); "
                            "MS-DIAL ignores it."
                        ),
                        hint="Use 'true' or 'false'.",
                    )
                )

    return diags
