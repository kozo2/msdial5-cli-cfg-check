"""Faithful Python emulation of MS-DIAL 5's MSP and Text annotator settings TSV readers."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .csv_parser import detect_bom_and_decode


def normalize_tsv_header(text: str) -> str:
    """Match ConfigParser.NormalizeHeader: trim -> strip quotes -> lower -> alnum only."""
    cleaned = text.strip().strip('"').lower()
    return "".join(ch for ch in cleaned if ch.isalnum())


class AnnotatorRow(BaseModel):
    """One data row in an MSP or Text annotator settings TSV."""

    model_config = ConfigDict(extra="forbid")

    line_number: int
    raw_fields: list[str]
    fields_by_header: dict[str, str] = Field(default_factory=dict)


class ParsedAnnotatorTsv(BaseModel):
    """Parsed representation of an MSP or Text annotator settings TSV."""

    model_config = ConfigDict(extra="forbid")

    path: str
    bom: str | None = None
    has_non_ascii_without_bom: bool = False
    header_line_number: int | None = None
    raw_headers: list[str] = Field(default_factory=list)
    normalized_headers: list[str] = Field(default_factory=list)
    rows: list[AnnotatorRow] = Field(default_factory=list)


def parse_annotator_tsv(tsv_path: Path) -> ParsedAnnotatorTsv:
    """Parse an annotator settings TSV matching ConfigParser.ReadMsp/TextAnnotatorSettingsTable."""
    raw_bytes = tsv_path.read_bytes()
    text, bom, has_non_ascii_without_bom = detect_bom_and_decode(raw_bytes)

    non_comment: list[tuple[int, str]] = []
    for idx, line in enumerate(text.splitlines(), start=1):
        if line and not line.lstrip().startswith("#"):
            non_comment.append((idx, line))

    parsed = ParsedAnnotatorTsv(
        path=str(tsv_path),
        bom=bom,
        has_non_ascii_without_bom=has_non_ascii_without_bom,
    )
    if not non_comment:
        return parsed

    header_line_no, header_line = non_comment[0]
    raw_headers = header_line.split("\t")
    norm_headers = [normalize_tsv_header(h) for h in raw_headers]
    parsed.header_line_number = header_line_no
    parsed.raw_headers = raw_headers
    parsed.normalized_headers = norm_headers

    for line_no, line in non_comment[1:]:
        raw_fields = line.split("\t")
        by_header: dict[str, str] = {}
        for col_idx, nh in enumerate(norm_headers):
            if nh and nh not in by_header and col_idx < len(raw_fields):
                by_header[nh] = raw_fields[col_idx].strip().strip('"')
        parsed.rows.append(
            AnnotatorRow(
                line_number=line_no,
                raw_fields=raw_fields,
                fields_by_header=by_header,
            )
        )

    return parsed
