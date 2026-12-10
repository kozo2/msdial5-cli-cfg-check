"""Command-line interface for msdial5-cli-cfg-check."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import cast

from . import (
    ALL_MODES,
    DEFAULT_MSDIAL_VERSION,
    SUPPORTED_VERSIONS,
    ProcessingMode,
    ValidationReport,
    __version__,
    validate_input_csv,
    validate_method_file,
    validate_run,
)


def _add_common_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--cwd",
        type=Path,
        default=None,
        help="Working directory from which MSDIALCUI will be launched (default: current directory).",
    )
    parser.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text).",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Treat warnings as failures (exit code 1).",
    )
    parser.add_argument(
        "--no-info",
        action="store_true",
        help="Hide INFO-level messages in text output.",
    )
    parser.add_argument(
        "--msdial-version",
        choices=SUPPORTED_VERSIONS,
        default=DEFAULT_MSDIAL_VERSION,
        help=f"Target MS-DIAL Console version profile (default: {DEFAULT_MSDIAL_VERSION}).",
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="msdial5-cfg-check",
        description="Pre-flight validator for MS-DIAL 5 Console App (MSDIALCUI) input CSVs and method files.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")

    subparsers = parser.add_subparsers(dest="command", required=True)

    # Mirror MSDIALCUI's five processing commands
    for mode in ALL_MODES:
        mode_parser = subparsers.add_parser(
            mode,
            help=f"Pre-flight check for `MSDIALCUI {mode}` inputs and method file.",
        )
        mode_parser.add_argument(
            "-i",
            "--input",
            type=Path,
            required=True,
            help="Input CSV file, raw-data folder, or single raw data file.",
        )
        mode_parser.add_argument(
            "-m",
            "--method",
            type=Path,
            required=True,
            help="MS-DIAL method file.",
        )
        mode_parser.add_argument(
            "-o",
            "--output",
            type=Path,
            default=None,
            help="Output folder passed to MSDIALCUI (checked for writability).",
        )
        mode_parser.add_argument(
            "-p",
            "--project",
            action="store_true",
            help="Mirror MSDIALCUI -p (also verifies project directory writability).",
        )
        if mode != "gcms":
            mode_parser.add_argument(
                "-t",
                "--target",
                type=float,
                default=None,
                help="Mirror MSDIALCUI -t target m/z.",
            )
        mode_parser.add_argument(
            "--inspect-raw",
            action="store_true",
            help="Peek into .mzML XML headers to check polarity, centroid/profile, and AIF collision energy.",
        )
        _add_common_flags(mode_parser)

    # Single-file check: CSV
    csv_parser = subparsers.add_parser(
        "check-csv",
        help="Validate an MS-DIAL Console input CSV file on its own.",
    )
    csv_parser.add_argument("csv_file", type=Path, help="Path to the input CSV file.")
    csv_parser.add_argument(
        "--no-alignment",
        action="store_true",
        help="Assume 'Together with alignment: False' (downgrades duplicate file_name from error to warning).",
    )
    _add_common_flags(csv_parser)

    # Single-file check: Method file
    method_parser = subparsers.add_parser(
        "check-method",
        help="Validate an MS-DIAL Console method file on its own.",
    )
    method_parser.add_argument("method_file", type=Path, help="Path to the method file.")
    method_parser.add_argument(
        "--mode",
        choices=ALL_MODES,
        default=None,
        help="Processing mode for mode-specific key checks (lcms, gcms, dims, imms, lcimms).",
    )
    _add_common_flags(method_parser)

    # Export JSON Schema for ValidationReport
    subparsers.add_parser(
        "report-schema",
        help="Print the JSON Schema for `--format json` output.",
    )

    return parser


def _emit_report(report: ValidationReport, *, fmt: str, include_info: bool, strict: bool) -> int:
    if fmt == "json":
        print(report.model_dump_json(indent=2))
    else:
        print(report.format_text(include_info=include_info))
    return report.exit_code(strict=strict)


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry point returning process exit code (0=ok, 1=validation failure, 2=usage/IO error)."""
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "report-schema":
        print(json.dumps(ValidationReport.model_json_schema(), indent=2))
        return 0

    try:
        if args.command == "check-csv":
            if not args.csv_file.is_file():
                print(f"Error: CSV file not found: {args.csv_file}", file=sys.stderr)
                return 2
            report = validate_input_csv(
                args.csv_file,
                cwd=args.cwd,
                msdial_version=args.msdial_version,
                together_with_alignment=not args.no_alignment,
            )
            return _emit_report(
                report,
                fmt=args.format,
                include_info=not args.no_info,
                strict=args.strict,
            )

        if args.command == "check-method":
            if not args.method_file.is_file():
                print(f"Error: Method file not found: {args.method_file}", file=sys.stderr)
                return 2
            report = validate_method_file(
                args.method_file,
                mode=cast(ProcessingMode | None, args.mode),
                cwd=args.cwd,
                msdial_version=args.msdial_version,
            )
            return _emit_report(
                report,
                fmt=args.format,
                include_info=not args.no_info,
                strict=args.strict,
            )

        # Full run mode: lcms / gcms / dims / imms / lcimms
        if not args.method.is_file():
            print(f"Error: Method file not found: {args.method}", file=sys.stderr)
            return 2

        report = validate_run(
            mode=cast(ProcessingMode, args.command),
            input_path=args.input,
            method_path=args.method,
            output_dir=args.output,
            project=args.project,
            target_mz=getattr(args, "target", None),
            cwd=args.cwd,
            inspect_raw=args.inspect_raw,
            msdial_version=args.msdial_version,
        )
        return _emit_report(
            report,
            fmt=args.format,
            include_info=not args.no_info,
            strict=args.strict,
        )
    except OSError as exc:
        print(f"I/O error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
