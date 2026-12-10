"""Faithful Python emulation of MS-DIAL 5's ConfigParser.readFieldValues."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from .csv_parser import detect_bom_and_decode


class MethodLine(BaseModel):
    """One non-empty, non-comment line from an MS-DIAL method file."""

    model_config = ConfigDict(extra="forbid")

    line_number: int
    raw_line: str
    is_readable: bool
    key: str = ""
    value: str = ""
    separator: str | None = None
    was_quoted: bool = False


class ParsedMethodFile(BaseModel):
    """Low-level parsed representation of a method file."""

    model_config = ConfigDict(extra="forbid")

    path: str
    bom: str | None = None
    has_non_ascii_without_bom: bool = False
    entries: list[MethodLine] = Field(default_factory=list)


def parse_method_line(raw_line: str, line_number: int) -> MethodLine | None:
    """Emulate ConfigParser.readFieldValues / MethodParameterReader.ReadFieldValues.

    Returns None for blank lines and comment lines starting with '#' (after TrimStart).
    Returns a MethodLine with is_readable=False for malformed non-empty, non-comment lines.
    """
    if not raw_line or raw_line.strip() == "":
        return None
    if raw_line.lstrip().startswith("#"):
        return None
    if len(raw_line) < 2:
        return MethodLine(
            line_number=line_number,
            raw_line=raw_line,
            is_readable=False,
        )

    colon_index = raw_line.find(":")
    equals_index = raw_line.find("=")
    if colon_index < 0 and equals_index < 0:
        return MethodLine(
            line_number=line_number,
            raw_line=raw_line,
            is_readable=False,
        )

    if colon_index < 0:
        sep_idx = equals_index
        sep_char = "="
    elif equals_index < 0 or colon_index < equals_index:
        sep_idx = colon_index
        sep_char = ":"
    else:
        sep_idx = equals_index
        sep_char = "="

    key = raw_line[:sep_idx].strip()
    value = raw_line[sep_idx + 1 :].strip()
    was_quoted = False
    if len(value) >= 2 and (
        (value[0] == '"' and value[-1] == '"') or (value[0] == "'" and value[-1] == "'")
    ):
        value = value[1:-1].strip()
        was_quoted = True

    return MethodLine(
        line_number=line_number,
        raw_line=raw_line,
        is_readable=True,
        key=key,
        value=value,
        separator=sep_char,
        was_quoted=was_quoted,
    )


def parse_method_file(method_path: Path) -> ParsedMethodFile:
    """Read and parse a method file preserving encoding, line numbers, and exact MS-DIAL splitting."""
    raw_bytes = method_path.read_bytes()
    text, bom, has_non_ascii_without_bom = detect_bom_and_decode(raw_bytes)
    entries: list[MethodLine] = []
    for idx, line in enumerate(text.splitlines(), start=1):
        parsed_line = parse_method_line(line, idx)
        if parsed_line is not None:
            entries.append(parsed_line)

    return ParsedMethodFile(
        path=str(method_path),
        bom=bom,
        has_non_ascii_without_bom=has_non_ascii_without_bom,
        entries=entries,
    )
