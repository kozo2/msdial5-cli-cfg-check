"""Validator for MS-DIAL 5 Console method files (MTH001-MTH016)."""

from __future__ import annotations

import difflib
import filecmp
import math
import os
import re
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from ..diagnostics import (
    Diagnostic,
    MethodKeysSummary,
    OverriddenKeyEntry,
    RepeatedKeyEntry,
    Severity,
    ValidationReport,
)
from ..parsers.method_parser import parse_method_file
from ..schemas import DEFAULT_MSDIAL_VERSION, KeyKind, KeySpec, ProcessingMode, load_method_schema
from .annotator_tsv import validate_annotator_tsv

_INT_RE = re.compile(r"^[+-]?\d+$")
_ADDUCT_RE = re.compile(r"^\[[0-9]*M[^\]]*\][0-9]*([+-])$")
_INLINE_COMMENT_RE = re.compile(r"\s+#")
_ENV_VAR_RE = re.compile(r"%([^%]+)%")

_CRITICAL_SILENT_ENUM_KEYS = frozenset(
    {
        "ion mode",
        "ms1 data type",
        "ms2 data type",
        "target omics",
        "acquisition type",
        "machine category",
    }
)


class MethodValidationContext(BaseModel):
    """Effective parsed method-file settings passed to cross-file validation."""

    model_config = ConfigDict(extra="forbid")

    method_path: Path
    cwd: Path
    mode: ProcessingMode | None = None
    ion_mode: str | None = None
    ms1_data_type: str | None = None
    ms2_data_type: str | None = None
    machine_category: str | None = None
    acquisition_type: str | None = None
    together_with_alignment: bool = True
    blank_filtering_enabled: bool = False
    interpolate_blanks_by_analytical_order: bool = False
    alignment_reference_file_id: int | None = None
    auto_rt_reference_file_id: int | None = None
    non_labeled_reference_id: int | None = None
    fully_labeled_reference_id: int | None = None
    applied_values: dict[str, str] = Field(default_factory=dict)


def _expand_env_vars(raw_path: str) -> str:
    """Expand both Windows-style %VAR% (C# Environment.ExpandEnvironmentVariables) and $VAR."""
    expanded = _ENV_VAR_RE.sub(lambda m: os.environ.get(m.group(1), m.group(0)), raw_path)
    return os.path.expandvars(expanded)


def _parse_float_invariant(text: str) -> float | None:
    stripped = text.strip()
    if "," in stripped:
        return None
    try:
        val = float(stripped)
    except ValueError:
        return None
    return val if math.isfinite(val) else None


def _parse_count_invariant(text: str) -> int | None:
    stripped = text.strip()
    if _INT_RE.match(stripped):
        val = int(stripped)
        if -(2**31) <= val <= 2**31 - 1:
            return val
        return None
    fval = _parse_float_invariant(stripped)
    if fval is not None and abs(fval - round(fval)) < 1e-9:
        rounded = round(fval)
        if -(2**31) <= rounded <= 2**31 - 1:
            return rounded
    return None


def _parse_strict_int(text: str) -> int | None:
    stripped = text.strip()
    if _INT_RE.match(stripped):
        val = int(stripped)
        if -(2**31) <= val <= 2**31 - 1:
            return val
    return None


def _parse_bool_strict(text: str) -> bool | None:
    low = text.strip().lower()
    if low == "true":
        return True
    if low == "false":
        return False
    return None


def _is_same_file(first: Path, second: Path) -> bool:
    if str(first).lower() == str(second).lower():
        return True
    if not first.exists() or not second.exists() or first.is_dir() or second.is_dir():
        return False
    try:
        if first.samefile(second):
            return True
    except OSError:
        pass
    try:
        return filecmp.cmp(first, second, shallow=False)
    except OSError:
        return False


def _validate_bounds(spec: KeySpec, num: float) -> str | None:
    if spec.min_value is not None:
        if spec.exclusive_min and not (num > spec.min_value):
            return f"must be strictly greater than {spec.min_value}, got {num}"
        if not spec.exclusive_min and num < spec.min_value:
            return f"must be >= {spec.min_value}, got {num}"
    if spec.max_value is not None:
        if spec.exclusive_max and not (num < spec.max_value):
            return f"must be strictly less than {spec.max_value}, got {num}"
        if not spec.exclusive_max and num > spec.max_value:
            return f"must be <= {spec.max_value}, got {num}"
    return None


def validate_method_file_with_context(
    method_path: Path,
    *,
    mode: ProcessingMode | None = None,
    cwd: Path | None = None,
    msdial_version: str = DEFAULT_MSDIAL_VERSION,
) -> tuple[ValidationReport, MethodValidationContext]:
    """Validate an MS-DIAL 5 method file and any referenced annotator TSVs."""
    schema = load_method_schema(msdial_version)
    lookup = schema.lookup_table()
    noop_map = schema.noop_table()
    resolved_cwd = (cwd or Path.cwd()).resolve()
    method_dir = method_path.resolve().parent
    method_str = str(method_path)

    diags: list[Diagnostic] = []
    ctx = MethodValidationContext(method_path=method_path, cwd=resolved_cwd, mode=mode)
    parsed = parse_method_file(method_path)

    # MTH012: Non-ASCII without BOM in ASCII-read modes (lcms, dims, imms, lcimms)
    if parsed.has_non_ascii_without_bom and (
        mode is None or mode in schema.features.ascii_method_modes
    ):
        mode_note = (
            f"in '{mode}' mode"
            if mode is not None
            else "in lcms, dims, imms, and lcimms modes"
        )
        diags.append(
            Diagnostic(
                code="MTH012",
                severity=Severity.ERROR,
                file=method_str,
                message=(
                    f"Method file contains non-ASCII bytes without a UTF-8 BOM. "
                    f"MS-DIAL opens method files with Encoding.ASCII {mode_note} unless a BOM is present."
                ),
                hint="Re-save the method file as UTF-8 with BOM (utf-8-sig) or use ASCII-only text/paths.",
            )
        )

    applied_keys: list[str] = []
    unrecognised_keys: list[str] = []
    unusable_entries: list[str] = []
    blank_keys: list[str] = []
    not_applicable_keys: list[str] = []
    overridden_entries: list[OverriddenKeyEntry] = []

    # Track occurrences by exact case-insensitive spelling (matching MS-DIAL's MethodFileKeys)
    occurrences_count: dict[str, int] = {}
    occurrences_display: dict[str, str] = {}
    occurrences_used: dict[str, str | None] = {}
    occurrences_lines: dict[str, list[int]] = {}
    occurrence_order: list[str] = []

    # Track canonical parameter assignments for alias-conflict & range/blank checks
    canonical_used_str: dict[str, str] = {}
    canonical_used_num: dict[str, float] = {}
    canonical_used_line: dict[str, int] = {}
    canonical_spellings: dict[str, set[str]] = {}
    canonical_lines: dict[str, list[int]] = {}

    # Track Searched lipid class ordering relative to Ion mode
    lipid_class_lines: list[tuple[int, str]] = []
    ion_mode_lines: list[tuple[int, str]] = []

    # Track searched adducts for post-pass polarity check against final Ion mode
    parsed_adducts: list[tuple[int, str, str]] = []  # (line, adduct, '+'|'-')

    # Track referenced annotator TSVs (last valid line wins, matching ReadLast)
    msp_annotator_tsv_ref: tuple[int, str, str] | None = None
    text_annotator_tsv_ref: tuple[int, str, str] | None = None

    # Track all valid keys in the current mode for fuzzy typo suggestions
    valid_mode_keys = sorted(
        k
        for k, s in lookup.items()
        if mode is None or mode in s.modes
    )

    for entry in parsed.entries:
        # MTH001: Malformed line missing ':' or '='
        if not entry.is_readable or not entry.key:
            diags.append(
                Diagnostic(
                    code="MTH001",
                    severity=Severity.ERROR,
                    file=method_str,
                    line=entry.line_number,
                    message=(
                        f"Malformed line {entry.raw_line!r} has no 'Key: value' (or 'Key=value') "
                        "separator and is silently skipped by MS-DIAL."
                    ),
                    hint="Use 'Key: value' syntax or prefix comments with '#'.",
                )
            )
            continue

        key_lower = entry.key.lower()
        if key_lower not in occurrences_count:
            occurrences_count[key_lower] = 0
            occurrences_display[key_lower] = entry.key
            occurrences_used[key_lower] = None
            occurrences_lines[key_lower] = []
            occurrence_order.append(key_lower)
        occurrences_count[key_lower] += 1
        occurrences_lines[key_lower].append(entry.line_number)

        # MTH006: Blank value
        if entry.value == "":
            blank_keys.append(entry.key)
            diags.append(
                Diagnostic(
                    code="MTH006",
                    severity=Severity.INFO,
                    file=method_str,
                    line=entry.line_number,
                    field=entry.key,
                    message=f"Key '{entry.key}' is blank; MS-DIAL keeps its built-in default.",
                )
            )
            continue

        spec: KeySpec | None = lookup.get(key_lower)

        # MTH003: Unrecognized key
        if spec is None:
            unrecognised_keys.append(entry.key)
            if key_lower in noop_map:
                diags.append(
                    Diagnostic(
                        code="MTH003",
                        severity=Severity.WARNING,
                        file=method_str,
                        line=entry.line_number,
                        field=entry.key,
                        message=(
                            f"Key '{entry.key}' is not read by MS-DIAL Console and has NO EFFECT. "
                            f"{noop_map[key_lower]}"
                        ),
                        hint="Remove this key if you want a clean key report.",
                    )
                )
            else:
                suggestions = difflib.get_close_matches(key_lower, valid_mode_keys, n=2, cutoff=0.72)
                hint = (
                    f"Did you mean '{lookup[suggestions[0]].display_name}'?"
                    if suggestions
                    else "Check spelling against `./MSDIALCUI template <mode>`."
                )
                diags.append(
                    Diagnostic(
                        code="MTH003",
                        severity=Severity.WARNING,
                        file=method_str,
                        line=entry.line_number,
                        field=entry.key,
                        message=f"Unrecognized key '{entry.key}' has NO EFFECT; MS-DIAL ignores it.",
                        hint=hint,
                    )
                )
            continue

        # MTH004: Mode applicability check
        if mode is not None and mode not in spec.modes:
            if mode in spec.not_applicable_modes:
                not_applicable_keys.append(entry.key)
            else:
                unrecognised_keys.append(entry.key)
            allowed = ", ".join(spec.modes)
            extra_note = f" {spec.notes}" if spec.notes else ""
            diags.append(
                Diagnostic(
                    code="MTH004",
                    severity=Severity.WARNING,
                    file=method_str,
                    line=entry.line_number,
                    field=entry.key,
                    message=(
                        f"Key '{entry.key}' is not applicable in '{mode}' mode "
                        f"(applies to: {allowed}) and has NO EFFECT.{extra_note}"
                    ),
                    hint="Remove this key or verify you selected the intended processing mode.",
                )
            )
            continue

        # Track canonical alias usage
        canonical_spellings.setdefault(spec.canonical_key, set()).add(key_lower)
        canonical_lines.setdefault(spec.canonical_key, []).append(entry.line_number)

        # MTH002: Inline '#' comment heuristic on non-path / non-string values
        raw_val = entry.value
        has_inline_comment = (
            spec.kind not in {KeyKind.PATH, KeyKind.ANNOTATOR_TSV_PATH, KeyKind.STRING}
            and bool(_INLINE_COMMENT_RE.search(raw_val))
        )
        if has_inline_comment:
            diags.append(
                Diagnostic(
                    code="MTH002",
                    severity=Severity.WARNING,
                    file=method_str,
                    line=entry.line_number,
                    field=entry.key,
                    message=(
                        f"Value {raw_val!r} appears to contain an inline '#' comment. "
                        "MS-DIAL reads trailing text after a value as part of the value."
                    ),
                    hint="Move comments onto their own '#' lines.",
                )
            )

        # --- Type & domain validation per KeyKind ---
        ok_applied = False
        parsed_num: float | None = None

        if spec.kind == KeyKind.BOOL:
            bval = _parse_bool_strict(raw_val)
            if bval is None:
                code = "MTH016" if spec.hard_stop_on_unusable else "MTH007"
                stop_note = (
                    " MS-DIAL refuses the run on an unusable value for this switch."
                    if spec.hard_stop_on_unusable
                    else " MS-DIAL keeps the built-in default."
                )
                unusable_entries.append(f"{entry.key}: {raw_val}")
                diags.append(
                    Diagnostic(
                        code=code,
                        severity=Severity.ERROR,
                        file=method_str,
                        line=entry.line_number,
                        field=entry.key,
                        message=(
                            f"Invalid boolean value {raw_val!r} for '{entry.key}' "
                            f"(only 'True' or 'False' are accepted).{stop_note}"
                        ),
                        hint="Use 'True' or 'False' (not 'yes', 'no', '1', or '0').",
                    )
                )
            else:
                ok_applied = True
                if spec.canonical_key == "together with alignment":
                    ctx.together_with_alignment = bval
                elif spec.canonical_key == "remove feature based on peak height fold-change":
                    ctx.blank_filtering_enabled = bval
                elif (
                    spec.canonical_key
                    == "automatic rt correction interpolate blanks by analytical order"
                ):
                    ctx.interpolate_blanks_by_analytical_order = bval

        elif spec.kind == KeyKind.AUTO_OR_BOOL:
            if raw_val.strip().lower() in {"auto", "true", "false"}:
                ok_applied = True
            else:
                unusable_entries.append(f"{entry.key}: {raw_val}")
                diags.append(
                    Diagnostic(
                        code="MTH007",
                        severity=Severity.ERROR,
                        file=method_str,
                        line=entry.line_number,
                        field=entry.key,
                        message=(
                            f"Invalid value {raw_val!r} for '{entry.key}'; expected Auto, True, or False."
                        ),
                        hint="Set to 'Auto', 'True', or 'False'.",
                    )
                )

        elif spec.kind in {KeyKind.INT, KeyKind.COUNT, KeyKind.FLOAT}:
            if spec.kind == KeyKind.INT:
                ival = _parse_strict_int(raw_val)
                parsed_num = float(ival) if ival is not None else None
                type_desc = "strict integer"
            elif spec.kind == KeyKind.COUNT:
                cval = _parse_count_invariant(raw_val)
                parsed_num = float(cval) if cval is not None else None
                type_desc = "whole number"
            else:
                parsed_num = _parse_float_invariant(raw_val)
                type_desc = "number ('.' decimal separator)"

            if parsed_num is None:
                code = "MTH016" if spec.hard_stop_on_unusable else "MTH007"
                unusable_entries.append(f"{entry.key}: {raw_val}")
                diags.append(
                    Diagnostic(
                        code=code,
                        severity=Severity.ERROR,
                        file=method_str,
                        line=entry.line_number,
                        field=entry.key,
                        message=(
                            f"Unparseable {type_desc} {raw_val!r} for '{entry.key}'."
                        ),
                        hint=f"Provide a valid {type_desc} using '.' as decimal point.",
                    )
                )
            else:
                bound_err = _validate_bounds(spec, parsed_num)
                if bound_err is not None:
                    code = "MTH016" if spec.hard_stop_on_unusable else "MTH008"
                    unusable_entries.append(f"{entry.key}: {raw_val}")
                    diags.append(
                        Diagnostic(
                            code=code,
                            severity=Severity.ERROR,
                            file=method_str,
                            line=entry.line_number,
                            field=entry.key,
                            message=f"Out-of-range value for '{entry.key}': {bound_err}.",
                            hint="Adjust the parameter value to lie within MS-DIAL's valid range.",
                        )
                    )
                else:
                    ok_applied = True
                    int_val = round(parsed_num)
                    if spec.canonical_key == "alignment reference file id":
                        ctx.alignment_reference_file_id = int_val
                    elif spec.canonical_key == "automatic rt correction reference file id":
                        ctx.auto_rt_reference_file_id = int_val
                    elif spec.canonical_key == "non labeled reference id":
                        ctx.non_labeled_reference_id = int_val
                    elif spec.canonical_key == "fully labeled reference id":
                        ctx.fully_labeled_reference_id = int_val

        elif spec.kind == KeyKind.ENUM:
            assert spec.enum is not None
            enum_spec = spec.enum
            val_trimmed = raw_val.strip()
            candidate = val_trimmed
            if enum_spec.normalize_spaces_underscores:
                candidate = candidate.replace("_", "").replace(" ", "")
            if candidate.lower() in enum_spec.aliases:
                candidate = enum_spec.aliases[candidate.lower()]

            matched_canonical: str | None = None
            if enum_spec.case_sensitive:
                if candidate in enum_spec.values:
                    matched_canonical = candidate
            else:
                for allowed_val in enum_spec.values:
                    if candidate.lower() == allowed_val.lower():
                        matched_canonical = allowed_val
                        break

            # Handle integer enum values if MS-DIAL uses Enum.TryParse(..., out e) && Enum.IsDefined
            if matched_canonical is None and enum_spec.accepts_numeric_enum and _INT_RE.match(candidate):
                idx_val = int(candidate)
                if 0 <= idx_val < len(enum_spec.values):
                    matched_canonical = enum_spec.values[idx_val]

            if matched_canonical is not None:
                ok_applied = True
                if spec.canonical_key == "ion mode":
                    ctx.ion_mode = matched_canonical
                    ion_mode_lines.append((entry.line_number, matched_canonical))
                elif spec.canonical_key == "ms1 data type":
                    ctx.ms1_data_type = matched_canonical
                elif spec.canonical_key == "ms2 data type":
                    ctx.ms2_data_type = matched_canonical
                elif spec.canonical_key == "machine category":
                    ctx.machine_category = matched_canonical
                elif spec.canonical_key == "acquisition type":
                    ctx.acquisition_type = matched_canonical
            else:
                allowed_list = ", ".join(enum_spec.values)
                if enum_spec.silent_ignore_on_invalid:
                    # Check if it's purely a case mismatch on a case-sensitive key
                    case_match = next(
                        (v for v in enum_spec.values if v.lower() == candidate.lower()), None
                    )
                    sev = (
                        Severity.ERROR
                        if spec.canonical_key in _CRITICAL_SILENT_ENUM_KEYS
                        else Severity.WARNING
                    )
                    if case_match is not None:
                        msg = (
                            f"Case-sensitive key '{entry.key}' received {raw_val!r} instead of '{case_match}'. "
                            "MS-DIAL silently keeps the built-in default even though its .keys.json marks it applied."
                        )
                        hint = f"Change '{raw_val}' to exact case '{case_match}'."
                    else:
                        msg = (
                            f"Invalid value {raw_val!r} for '{entry.key}' (allowed: {allowed_list}). "
                            "MS-DIAL silently keeps the built-in default even though its .keys.json marks it applied."
                        )
                        hint = f"Use one of: {allowed_list}."
                    unusable_entries.append(f"{entry.key}: {raw_val}")
                    diags.append(
                        Diagnostic(
                            code="MTH013",
                            severity=sev,
                            file=method_str,
                            line=entry.line_number,
                            field=entry.key,
                            message=msg,
                            hint=hint,
                        )
                    )
                else:
                    unusable_entries.append(f"{entry.key}: {raw_val}")
                    diags.append(
                        Diagnostic(
                            code="MTH007",
                            severity=Severity.ERROR,
                            file=method_str,
                            line=entry.line_number,
                            field=entry.key,
                            message=(
                                f"Invalid value {raw_val!r} for '{entry.key}' (allowed: {allowed_list})."
                            ),
                            hint=f"Use one of: {allowed_list}.",
                        )
                    )

        elif spec.kind == KeyKind.ADDUCT_LIST:
            parts = [p.strip() for p in raw_val.split(",") if p.strip()]
            valid_adducts: list[tuple[str, str]] = []
            invalid_adducts: list[str] = []
            for part in parts:
                m = _ADDUCT_RE.match(part)
                if m:
                    valid_adducts.append((part, m.group(1)))
                else:
                    invalid_adducts.append(part)
            if not valid_adducts:
                unusable_entries.append(f"{entry.key}: {raw_val}")
                diags.append(
                    Diagnostic(
                        code="MTH007",
                        severity=Severity.ERROR,
                        file=method_str,
                        line=entry.line_number,
                        field=entry.key,
                        message=(
                            f"No valid adduct ions could be parsed from {raw_val!r}; "
                            "MS-DIAL ignores the line and keeps the default adduct list."
                        ),
                        hint="List comma-separated adducts such as '[M+H]+, [M+Na]+' or '[M-H]-, [M+HCOO]-'.",
                    )
                )
            else:
                ok_applied = True
                for adduct_str, sign in valid_adducts:
                    parsed_adducts.append((entry.line_number, adduct_str, sign))
                if invalid_adducts:
                    diags.append(
                        Diagnostic(
                            code="MTH011",
                            severity=Severity.WARNING,
                            file=method_str,
                            line=entry.line_number,
                            field=entry.key,
                            message=(
                                f"Unrecognized adduct entry(ies) silently dropped by MS-DIAL: "
                                f"{', '.join(invalid_adducts)}."
                            ),
                            hint="Check adduct ion syntax (e.g., '[M+H]+', '[M-H]-').",
                        )
                    )

        elif spec.kind == KeyKind.EXCLUDE_MASS_LIST:
            entries_raw = [seg.strip() for seg in raw_val.split(";") if seg.strip()]
            parsed_pairs: list[tuple[float, float]] = []
            malformed_reason: str | None = None
            if not entries_raw:
                malformed_reason = "list has no mass/tolerance pairs"
            else:
                for seg in entries_raw:
                    tokens = [t for t in re.split(r"[: \t]+", seg) if t]
                    if len(tokens) != 2:
                        malformed_reason = (
                            f"entry {seg!r} must have exactly 2 numbers (mass and tolerance)"
                        )
                        break
                    mass = _parse_float_invariant(tokens[0])
                    tol = _parse_float_invariant(tokens[1])
                    if mass is None or tol is None:
                        malformed_reason = (
                            f"entry {seg!r} has non-numeric or decimal-comma values"
                        )
                        break
                    if mass < 0:
                        malformed_reason = f"entry {seg!r} has negative mass {mass}"
                        break
                    if tol < 0.0001:
                        malformed_reason = (
                            f"entry {seg!r} has tolerance {tol} < 0.0001 (refused by MS-DIAL)"
                        )
                        break
                    parsed_pairs.append((mass, tol))

            if malformed_reason is not None:
                unusable_entries.append(f"{entry.key}: {raw_val}")
                diags.append(
                    Diagnostic(
                        code="MTH015",
                        severity=Severity.ERROR,
                        file=method_str,
                        line=entry.line_number,
                        field=entry.key,
                        message=(
                            f"Invalid 'Exclude mass list' ({malformed_reason}). "
                            "MS-DIAL rejects the ENTIRE list if any single entry is invalid."
                        ),
                        hint="Format as semicolon-separated 'mass:tol' or 'mass tol' pairs with mass >= 0 and tol >= 0.0001 (e.g., '149:0.5; 207:0.5').",
                    )
                )
            else:
                ok_applied = True
                for mass, tol in parsed_pairs:
                    if tol > 5.0:
                        diags.append(
                            Diagnostic(
                                code="MTH015",
                                severity=Severity.WARNING,
                                file=method_str,
                                line=entry.line_number,
                                field=entry.key,
                                message=(
                                    f"Exclude mass list entry 'mass={mass}, tolerance={tol}' has a very large "
                                    f"tolerance ({tol} Da), which will drop every peak in [{max(0.0, mass - tol):.4g}, {mass + tol:.4g}]."
                                ),
                                hint="If you listed two masses without tolerances (e.g. '149 207'), separate each 'mass:tol' pair with ';'.",
                            )
                        )

        elif spec.kind == KeyKind.LIPID_CLASS_LIST:
            ok_applied = True
            lipid_class_lines.append((entry.line_number, raw_val))
            for seg in raw_val.split(";"):
                seg_trimmed = seg.strip()
                if not seg_trimmed:
                    continue
                parts = seg_trimmed.split(" ")
                if len(parts) < 2 or not _ADDUCT_RE.match(parts[1]):
                    diags.append(
                        Diagnostic(
                            code="MTH014",
                            severity=Severity.WARNING,
                            file=method_str,
                            line=entry.line_number,
                            field=entry.key,
                            message=(
                                f"Malformed 'Searched lipid class' entry {seg_trimmed!r}; "
                                "expected '<LbmClass> <Adduct>' (e.g., 'PC [M+H]+')."
                            ),
                            hint="Separate lipid class and adduct with a single space and entries with ';'.",
                        )
                    )

        elif spec.kind == KeyKind.PATH:
            ok_applied = True
            expanded = _expand_env_vars(raw_val.strip())
            p_obj = Path(expanded)
            if p_obj.is_absolute():
                resolved_path = p_obj
                if not resolved_path.exists():
                    diags.append(
                        Diagnostic(
                            code="MTH010",
                            severity=Severity.ERROR,
                            file=method_str,
                            line=entry.line_number,
                            field=entry.key,
                            message=f"File not found for '{entry.key}': '{resolved_path}'.",
                            hint="Verify the absolute path exists and is readable.",
                        )
                    )
                elif resolved_path.is_file() and resolved_path.stat().st_size == 0:
                    diags.append(
                        Diagnostic(
                            code="MTH010",
                            severity=Severity.WARNING,
                            file=method_str,
                            line=entry.line_number,
                            field=entry.key,
                            message=f"File for '{entry.key}' is empty (0 bytes): '{resolved_path}'.",
                        )
                    )
            else:
                from_method = (method_dir / p_obj).resolve()
                from_cwd = (resolved_cwd / p_obj).resolve()
                m_exists = from_method.exists()
                c_exists = from_cwd.exists()
                if m_exists and c_exists and not _is_same_file(from_method, from_cwd):
                    resolved_path = from_method
                    diags.append(
                        Diagnostic(
                            code="MTH010",
                            severity=Severity.WARNING,
                            file=method_str,
                            line=entry.line_number,
                            field=entry.key,
                            message=(
                                f"Relative path '{raw_val}' matches DIFFERENT files in the method folder "
                                f"('{from_method}') and working directory ('{from_cwd}'). "
                                "MS-DIAL uses the file beside the method file."
                            ),
                            hint="Use an unambiguous path relative to the method file or an absolute path.",
                        )
                    )
                elif m_exists:
                    resolved_path = from_method
                elif c_exists:
                    resolved_path = from_cwd
                    diags.append(
                        Diagnostic(
                            code="MTH010",
                            severity=Severity.WARNING,
                            file=method_str,
                            line=entry.line_number,
                            field=entry.key,
                            message=(
                                f"Relative path '{raw_val}' was not found beside the method file "
                                f"('{from_method}'), only via working directory fallback ('{from_cwd}')."
                            ),
                            hint="Write library paths relative to the method file's folder so runs do not depend on CWD.",
                        )
                    )
                else:
                    resolved_path = from_method
                    diags.append(
                        Diagnostic(
                            code="MTH010",
                            severity=Severity.ERROR,
                            file=method_str,
                            line=entry.line_number,
                            field=entry.key,
                            message=(
                                f"File not found for '{entry.key}': '{raw_val}' "
                                f"(checked '{from_method}' and '{from_cwd}')."
                            ),
                            hint="Place the file at the path relative to the method file or fix the path.",
                        )
                    )

                if resolved_path.exists() and resolved_path.is_file() and resolved_path.stat().st_size == 0:
                    diags.append(
                        Diagnostic(
                            code="MTH010",
                            severity=Severity.WARNING,
                            file=method_str,
                            line=entry.line_number,
                            field=entry.key,
                            message=f"File for '{entry.key}' is empty (0 bytes): '{resolved_path}'.",
                        )
                    )

            if (
                spec.expected_extensions
                and resolved_path.suffix
                and resolved_path.suffix.lower() not in spec.expected_extensions
            ):
                diags.append(
                    Diagnostic(
                        code="MTH010",
                        severity=Severity.WARNING,
                        file=method_str,
                        line=entry.line_number,
                        field=entry.key,
                        message=(
                            f"Unexpected extension '{resolved_path.suffix}' for '{entry.key}' "
                            f"(expected: {', '.join(spec.expected_extensions)})."
                        ),
                        hint="Verify the right library file was assigned to this key.",
                    )
                )

        elif spec.kind == KeyKind.ANNOTATOR_TSV_PATH:
            ok_applied = True
            if spec.canonical_key == "msp annotator settings file path":
                msp_annotator_tsv_ref = (entry.line_number, entry.key, raw_val)
            elif spec.canonical_key == "text annotator settings file path":
                text_annotator_tsv_ref = (entry.line_number, entry.key, raw_val)

        else:
            ok_applied = True

        if ok_applied:
            applied_keys.append(entry.key)
            occurrences_used[key_lower] = raw_val
            canonical_used_str[spec.canonical_key] = raw_val
            canonical_used_line[spec.canonical_key] = entry.line_number
            ctx.applied_values[spec.canonical_key] = raw_val
            if parsed_num is not None:
                canonical_used_num[spec.canonical_key] = parsed_num

    # --- Post-pass checks ---

    # MTH005: Repeated keys (exact case-insensitive spelling) + alias collisions
    repeated_entries: list[RepeatedKeyEntry] = []
    for k_low in occurrence_order:
        cnt = occurrences_count[k_low]
        if cnt > 1:
            used_val = occurrences_used[k_low]
            repeated_entries.append(
                RepeatedKeyEntry(key=occurrences_display[k_low], lines=cnt, used=used_val)
            )
            used_desc = (
                f"last accepted value '{used_val}' wins"
                if used_val is not None
                else "no line was applied"
            )
            diags.append(
                Diagnostic(
                    code="MTH005",
                    severity=Severity.WARNING,
                    file=method_str,
                    line=occurrences_lines[k_low][-1],
                    field=occurrences_display[k_low],
                    message=(
                        f"Key '{occurrences_display[k_low]}' is written on {cnt} lines "
                        f"({', '.join(map(str, occurrences_lines[k_low]))}); {used_desc}."
                    ),
                    hint="Keep only a single line per parameter to avoid ambiguity.",
                )
            )

    for canon_key, spellings in canonical_spellings.items():
        if len(spellings) > 1:
            diags.append(
                Diagnostic(
                    code="MTH005",
                    severity=Severity.WARNING,
                    file=method_str,
                    line=canonical_lines[canon_key][-1],
                    field=canon_key,
                    message=(
                        f"Parameter '{canon_key}' is set via multiple aliases ({', '.join(sorted(spellings))}) "
                        f"on lines {', '.join(map(str, canonical_lines[canon_key]))}; last line wins."
                    ),
                    hint="Use a single canonical key spelling per parameter.",
                )
            )

    # MTH008: Cross-key range pair checks (begin < end)
    for pair in schema.range_pairs:
        if mode is not None and mode not in pair.modes:
            continue
        b_num = canonical_used_num.get(pair.begin_key)
        e_num = canonical_used_num.get(pair.end_key)
        if b_num is not None and e_num is not None:
            bad = (b_num >= e_num) if pair.strict else (b_num > e_num)
            if bad:
                op = "<" if pair.strict else "<="
                diags.append(
                    Diagnostic(
                        code="MTH008",
                        severity=Severity.ERROR,
                        file=method_str,
                        line=canonical_used_line.get(pair.end_key),
                        field=pair.end_key,
                        message=(
                            f"Invalid range: '{pair.begin_key}' ({b_num}) must be {op} "
                            f"'{pair.end_key}' ({e_num})."
                        ),
                        hint="Ensure the begin value is smaller than the end value.",
                    )
                )

    # MTH009: Blank filtering shorthand conflict (exact port of ConfigParser.BlankFilteringConflict)
    bf_mode = canonical_used_str.get("blank filtering")
    bf_fc = canonical_used_num.get("fold change for blank filtering")
    bf_max = canonical_used_num.get("sample max / blank average")
    bf_ave = canonical_used_num.get("sample average / blank average")
    if bf_max is not None and bf_ave is not None:
        diags.append(
            Diagnostic(
                code="MTH009",
                severity=Severity.ERROR,
                file=method_str,
                line=max(
                    canonical_used_line["sample max / blank average"],
                    canonical_used_line["sample average / blank average"],
                ),
                field="Blank filtering",
                message=(
                    f"Both 'Sample max / blank average: {bf_max}' and "
                    f"'Sample average / blank average: {bf_ave}' are set. "
                    "MS-DIAL 5 refuses method files that set both shorthand keys (even to the same value)."
                ),
                hint="Remove one shorthand key, or use 'Blank filtering' and 'Fold change for blank filtering' instead.",
            )
        )
    elif bf_max is not None or bf_ave is not None:
        shorthand_key = (
            "Sample max / blank average" if bf_max is not None else "Sample average / blank average"
        )
        shorthand_val = bf_max if bf_max is not None else bf_ave
        assert shorthand_val is not None
        shorthand_mode = (
            "samplemaxoverblankave" if bf_max is not None else "sampleaveoverblankave"
        )
        shorthand_line = canonical_used_line[shorthand_key.lower()]
        if bf_mode is not None:
            norm_bf_mode = bf_mode.strip().lower()
            if norm_bf_mode == "0":
                norm_bf_mode = "samplemaxoverblankave"
            elif norm_bf_mode == "1":
                norm_bf_mode = "sampleaveoverblankave"
            if norm_bf_mode != shorthand_mode:
                diags.append(
                    Diagnostic(
                        code="MTH009",
                        severity=Severity.ERROR,
                        file=method_str,
                        line=shorthand_line,
                        field="Blank filtering",
                        message=(
                            f"'Blank filtering: {bf_mode}' disagrees with '{shorthand_key}: {shorthand_val}'. "
                            "MS-DIAL refuses the run on conflicting blank filtering keys."
                        ),
                        hint="Remove the shorthand key or make 'Blank filtering' match it.",
                    )
                )
        if bf_fc is not None and not math.isclose(bf_fc, shorthand_val, rel_tol=1e-6, abs_tol=1e-6):
            diags.append(
                Diagnostic(
                    code="MTH009",
                    severity=Severity.ERROR,
                    file=method_str,
                    line=shorthand_line,
                    field="Fold change for blank filtering",
                    message=(
                        f"'Fold change for blank filtering: {bf_fc}' disagrees with "
                        f"'{shorthand_key}: {shorthand_val}'. MS-DIAL refuses the run."
                    ),
                    hint="Remove the shorthand key or make the fold-change values match.",
                )
            )

    # MTH011: Searched adduct polarity vs Ion mode
    if ctx.ion_mode is not None and parsed_adducts:
        expected_sign = "+" if ctx.ion_mode == "Positive" else "-"
        for line_no, adduct_str, sign in parsed_adducts:
            if sign != expected_sign:
                diags.append(
                    Diagnostic(
                        code="MTH011",
                        severity=Severity.WARNING,
                        file=method_str,
                        line=line_no,
                        field="Searched adduct ions",
                        message=(
                            f"Adduct '{adduct_str}' has polarity '{sign}', which conflicts with "
                            f"'Ion mode: {ctx.ion_mode}'."
                        ),
                        hint=f"Use {ctx.ion_mode.lower()}-mode adducts ending in '{expected_sign}'.",
                    )
                )

    # MTH014: Searched lipid class ordering trap relative to Ion mode
    if lipid_class_lines:
        first_ion_line = ion_mode_lines[0][0] if ion_mode_lines else None
        for lc_line, _ in lipid_class_lines:
            if (
                first_ion_line is not None
                and lc_line < first_ion_line
                and ctx.ion_mode == "Negative"
            ):
                diags.append(
                    Diagnostic(
                        code="MTH014",
                        severity=Severity.WARNING,
                        file=method_str,
                        line=lc_line,
                        field="Searched lipid class",
                        message=(
                            f"'Searched lipid class' (line {lc_line}) appears BEFORE "
                            f"'Ion mode: Negative' (line {first_ion_line}). "
                            "MS-DIAL filters lipid queries by IonMode immediately on read, "
                            "so Negative-mode lipid classes will be skipped."
                        ),
                        hint="Move 'Ion mode: Negative' above 'Searched lipid class'.",
                    )
                )

    # MTH016: GC-MS Accuracy type: IsNominal overrides Mass slice width / MS1 tolerance for centroid
    if mode == "gcms" and canonical_used_str.get("accuracy type", "").lower() == "isnominal":
        for overridden_key in ("mass slice width", "ms1 tolerance for centroid"):
            val_num = canonical_used_num.get(overridden_key)
            if val_num is not None and not math.isclose(val_num, 0.5, abs_tol=1e-6):
                reason = "GC-MS with 'Accuracy type: IsNominal' forces this value to 0.5."
                overridden_entries.append(
                    OverriddenKeyEntry(
                        key=overridden_key,
                        value=canonical_used_str[overridden_key],
                        reason=reason,
                    )
                )
                diags.append(
                    Diagnostic(
                        code="MTH016",
                        severity=Severity.WARNING,
                        file=method_str,
                        line=canonical_used_line.get(overridden_key),
                        field=overridden_key,
                        message=(
                            f"'{overridden_key}: {canonical_used_str[overridden_key]}' is overridden to 0.5 "
                            "because 'Accuracy type: IsNominal' is set in gcms mode."
                        ),
                        hint="Use 'Accuracy type: IsAccurate' for high-resolution GC-MS or set the value to 0.5.",
                    )
                )

    # Validate referenced LC-MS annotator settings TSVs (last valid line wins, strict method_dir resolution)
    if msp_annotator_tsv_ref is not None:
        ref_line, ref_key, ref_raw = msp_annotator_tsv_ref
        p = Path(ref_raw.strip())
        resolved_tsv = p if p.is_absolute() else (method_dir / p).resolve()
        diags.extend(
            validate_annotator_tsv(
                resolved_tsv,
                kind="msp",
                method_file=method_str,
                method_line=ref_line,
                method_key=ref_key,
            )
        )

    if text_annotator_tsv_ref is not None:
        ref_line, ref_key, ref_raw = text_annotator_tsv_ref
        p = Path(ref_raw.strip())
        resolved_tsv = p if p.is_absolute() else (method_dir / p).resolve()
        diags.extend(
            validate_annotator_tsv(
                resolved_tsv,
                kind="text",
                method_file=method_str,
                method_line=ref_line,
                method_key=ref_key,
            )
        )

    summary = MethodKeysSummary(
        applied=applied_keys,
        unrecognised=unrecognised_keys,
        unusable=unusable_entries,
        blank=blank_keys,
        repeated=repeated_entries,
        not_applicable=not_applicable_keys,
        overridden=overridden_entries,
    )
    report = ValidationReport(
        msdial_version=schema.msdial_version,
        mode=mode,
        diagnostics=diags,
        method_keys=summary,
    )
    return report, ctx
