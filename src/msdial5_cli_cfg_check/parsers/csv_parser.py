"""Faithful Python emulation of MS-DIAL 5's AnalysisFilesParser.ReadCsvContents."""

from __future__ import annotations

import codecs
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

RECOGNIZED_CSV_COLUMNS: tuple[str, ...] = (
    "file_path",
    "file_name",
    "file_type",
    "class_id",
    "acquisition_type",
    "batch_order",
    "analytical_order",
    "factor",
)


def detect_bom_and_decode(raw_bytes: bytes) -> tuple[str, str | None, bool]:
    """Decode bytes the way C# StreamReader(path, Encoding.ASCII) with BOM detection does.

    Returns:
        (decoded_text, bom_name_or_none, has_non_ascii_without_bom)
    """
    if raw_bytes.startswith(codecs.BOM_UTF8):
        return raw_bytes[len(codecs.BOM_UTF8) :].decode("utf-8", errors="replace"), "utf-8-sig", False
    if raw_bytes.startswith(codecs.BOM_UTF16_LE):
        return raw_bytes[len(codecs.BOM_UTF16_LE) :].decode("utf-16-le", errors="replace"), "utf-16-le", False
    if raw_bytes.startswith(codecs.BOM_UTF16_BE):
        return raw_bytes[len(codecs.BOM_UTF16_BE) :].decode("utf-16-be", errors="replace"), "utf-16-be", False

    has_non_ascii = any(b >= 0x80 for b in raw_bytes)
    # Decode with UTF-8 replace so we can still inspect text & report readable messages,
    # while recording that MS-DIAL's Encoding.ASCII reader would corrupt non-ASCII bytes.
    return raw_bytes.decode("utf-8", errors="replace"), None, has_non_ascii


def normalize_csv_header(raw_header: str) -> str:
    """Match AnalysisFilesParser.cs header normalization: lower -> trim -> space to underscore."""
    return raw_header.lower().strip().replace(" ", "_")


class CsvRow(BaseModel):
    """One non-comment data line parsed via raw comma splitting (matching AnalysisFilesParser.cs)."""

    model_config = ConfigDict(extra="forbid")

    line_number: int
    data_index: int  # 0-based counter in AnalysisFilesParser
    raw_line: str
    raw_fields: list[str]
    is_blank: bool = False
    # Exact strings extracted for each recognized header (None if column missing or row too short)
    file_path: str | None = None
    file_name: str | None = None
    file_type: str | None = None
    class_id: str | None = None
    acquisition_type: str | None = None
    batch_order: str | None = None
    analytical_order: str | None = None
    factor: str | None = None
    extra_values: dict[str, str] = Field(default_factory=dict)


class ParsedCsv(BaseModel):
    """Result of faithful low-level parsing of an MS-DIAL input CSV file."""

    model_config = ConfigDict(extra="forbid")

    path: str
    bom: str | None = None
    has_non_ascii_without_bom: bool = False
    header_line_number: int | None = None
    raw_header_line: str | None = None
    raw_headers: list[str] = Field(default_factory=list)
    normalized_headers: list[str] = Field(default_factory=list)
    # Index of first occurrence for each recognized column (-1 if absent)
    column_indices: dict[str, int] = Field(default_factory=dict)
    duplicate_headers: list[str] = Field(default_factory=list)
    rows: list[CsvRow] = Field(default_factory=list)


def parse_input_csv(csv_path: Path) -> ParsedCsv:
    """Parse an input CSV using MS-DIAL's exact line-splitting and header rules."""
    raw_bytes = csv_path.read_bytes()
    text, bom, has_non_ascii_without_bom = detect_bom_and_decode(raw_bytes)
    lines = text.splitlines()

    parsed = ParsedCsv(
        path=str(csv_path),
        bom=bom,
        has_non_ascii_without_bom=has_non_ascii_without_bom,
    )

    line_idx = 0
    # 1. Find header: first line not starting with '#' (column 0, matching header.StartsWith("#"))
    while line_idx < len(lines):
        line = lines[line_idx]
        line_number = line_idx + 1
        line_idx += 1
        if line.startswith("#"):
            continue
        parsed.header_line_number = line_number
        parsed.raw_header_line = line
        raw_headers = line.split(",")
        norm_headers = [normalize_csv_header(h) for h in raw_headers]
        parsed.raw_headers = raw_headers
        parsed.normalized_headers = norm_headers

        seen: set[str] = set()
        dups: list[str] = []
        for nh in norm_headers:
            if nh in seen and nh not in dups:
                dups.append(nh)
            seen.add(nh)
        parsed.duplicate_headers = dups

        col_indices: dict[str, int] = {}
        for col in RECOGNIZED_CSV_COLUMNS:
            try:
                col_indices[col] = norm_headers.index(col)
            except ValueError:
                col_indices[col] = -1
        parsed.column_indices = col_indices
        break

    if parsed.header_line_number is None:
        return parsed

    # Identify extra column indices (first occurrence of any non-recognized header)
    extra_col_indices: list[tuple[str, int]] = []
    seen_extra: set[str] = set()
    for idx, nh in enumerate(parsed.normalized_headers):
        if nh not in RECOGNIZED_CSV_COLUMNS and nh and nh not in seen_extra:
            extra_col_indices.append((nh, idx))
            seen_extra.add(nh)

    # 2. Parse remaining lines
    data_index = 0
    while line_idx < len(lines):
        line = lines[line_idx]
        line_number = line_idx + 1
        line_idx += 1
        if line.startswith("#"):
            continue

        is_blank = line.strip() == ""
        fields = line.split(",")

        def _get(col_name: str, _fields: list[str] = fields) -> str | None:
            cidx = parsed.column_indices.get(col_name, -1)
            if cidx < 0 or cidx >= len(_fields):
                return None
            return _fields[cidx]

        extra_vals: dict[str, str] = {}
        for extra_name, extra_idx in extra_col_indices:
            if extra_idx < len(fields):
                extra_vals[extra_name] = fields[extra_idx]

        parsed.rows.append(
            CsvRow(
                line_number=line_number,
                data_index=data_index,
                raw_line=line,
                raw_fields=fields,
                is_blank=is_blank,
                file_path=_get("file_path"),
                file_name=_get("file_name"),
                file_type=_get("file_type"),
                class_id=_get("class_id"),
                acquisition_type=_get("acquisition_type"),
                batch_order=_get("batch_order"),
                analytical_order=_get("analytical_order"),
                factor=_get("factor"),
                extra_values=extra_vals,
            )
        )
        data_index += 1

    return parsed
