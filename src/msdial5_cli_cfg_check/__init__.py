"""Pre-flight validator for MS-DIAL 5 Console App (MSDIALCUI) input files."""

from __future__ import annotations

from pathlib import Path

from .diagnostics import (
    Diagnostic,
    MethodKeysSummary,
    OverriddenKeyEntry,
    RepeatedKeyEntry,
    Severity,
    ValidationReport,
    ValidationSummary,
)
from .schemas import (
    ALL_MODES,
    DEFAULT_MSDIAL_VERSION,
    SUPPORTED_VERSIONS,
    MethodSchema,
    ProcessingMode,
    load_method_schema,
)
from .validators.cross_check import validate_cross_checks
from .validators.input_csv import CsvValidationContext, validate_input_csv_with_context
from .validators.method_file import validate_method_file_with_context
from .validators.raw_mzml import inspect_mzml_headers

__version__ = "0.1.0"


def validate_input_csv(
    csv_path: str | Path,
    *,
    cwd: str | Path | None = None,
    msdial_version: str = DEFAULT_MSDIAL_VERSION,
    together_with_alignment: bool = True,
) -> ValidationReport:
    """Validate an MS-DIAL 5 Console input CSV file."""
    path = Path(csv_path)
    cwd_path = Path(cwd) if cwd is not None else None
    report, _ = validate_input_csv_with_context(
        path,
        cwd=cwd_path,
        msdial_version=msdial_version,
        together_with_alignment=together_with_alignment,
    )
    return report


def validate_method_file(
    method_path: str | Path,
    *,
    mode: ProcessingMode | None = None,
    cwd: str | Path | None = None,
    msdial_version: str = DEFAULT_MSDIAL_VERSION,
) -> ValidationReport:
    """Validate an MS-DIAL 5 Console method file (and any referenced annotator TSVs)."""
    path = Path(method_path)
    cwd_path = Path(cwd) if cwd is not None else None
    report, _ = validate_method_file_with_context(
        path,
        mode=mode,
        cwd=cwd_path,
        msdial_version=msdial_version,
    )
    return report


def validate_run(
    *,
    mode: ProcessingMode,
    input_path: str | Path,
    method_path: str | Path,
    output_dir: str | Path | None = None,
    project: bool = False,
    target_mz: float | None = None,
    cwd: str | Path | None = None,
    inspect_raw: bool = False,
    msdial_version: str = DEFAULT_MSDIAL_VERSION,
) -> ValidationReport:
    """Run full pre-flight validation for an MSDIALCUI invocation."""
    in_path = Path(input_path)
    m_path = Path(method_path)
    out_path = Path(output_dir) if output_dir is not None else None
    cwd_path = Path(cwd) if cwd is not None else Path.cwd()

    # Validate method file first so Together with alignment and other flags inform CSV & cross checks
    method_report, method_ctx = validate_method_file_with_context(
        m_path,
        mode=mode,
        cwd=cwd_path,
        msdial_version=msdial_version,
    )

    combined = ValidationReport(
        msdial_version=method_report.msdial_version,
        mode=mode,
        method_keys=method_report.method_keys,
    )

    csv_ctx: CsvValidationContext | None = None
    if in_path.exists() and in_path.is_file() and in_path.suffix.lower() == ".csv":
        csv_report, csv_ctx = validate_input_csv_with_context(
            in_path,
            cwd=cwd_path,
            msdial_version=msdial_version,
            together_with_alignment=method_ctx.together_with_alignment,
        )
        combined.diagnostics.extend(csv_report.diagnostics)

    combined.diagnostics.extend(method_report.diagnostics)

    cross_diags = validate_cross_checks(
        mode=mode,
        input_path=in_path,
        csv_ctx=csv_ctx,
        method_ctx=method_ctx,
        output_dir=out_path,
        project=project,
        target_mz=target_mz,
        msdial_version=msdial_version,
    )
    combined.diagnostics.extend(cross_diags)

    if inspect_raw:
        raw_targets: list[tuple[Path, str | None]] = []
        if csv_ctx is not None:
            for row in csv_ctx.rows:
                if row.resolved_path is not None and row.resolved_path.is_file():
                    raw_targets.append((row.resolved_path, row.acquisition_type))
        elif in_path.is_dir():
            for child in sorted(in_path.iterdir()):
                if child.is_file() and child.suffix.lower() == ".mzml":
                    raw_targets.append((child, method_ctx.acquisition_type))
        elif in_path.is_file() and in_path.suffix.lower() == ".mzml":
            raw_targets.append((in_path, method_ctx.acquisition_type))

        for raw_file, acq_type in raw_targets:
            combined.diagnostics.extend(
                inspect_mzml_headers(
                    raw_file,
                    expected_ion_mode=method_ctx.ion_mode,
                    expected_ms1_data_type=method_ctx.ms1_data_type,
                    expected_ms2_data_type=method_ctx.ms2_data_type,
                    acquisition_type=acq_type,
                )
            )

    return combined


__all__ = [
    "ALL_MODES",
    "DEFAULT_MSDIAL_VERSION",
    "SUPPORTED_VERSIONS",
    "Diagnostic",
    "MethodKeysSummary",
    "MethodSchema",
    "OverriddenKeyEntry",
    "ProcessingMode",
    "RepeatedKeyEntry",
    "Severity",
    "ValidationReport",
    "ValidationSummary",
    "__version__",
    "load_method_schema",
    "validate_input_csv",
    "validate_method_file",
    "validate_run",
]
