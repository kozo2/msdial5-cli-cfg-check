"""Pydantic v2 diagnostic and validation report models."""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, computed_field


class Severity(str, Enum):
    """Diagnostic severity level."""

    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


class Diagnostic(BaseModel):
    """Single validation finding with location, code, and remediation hint."""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(min_length=1)
    severity: Severity
    message: str = Field(min_length=1)
    file: str | None = None
    line: int | None = None
    field: str | None = None
    hint: str | None = None

    def format_line(self) -> str:
        """Render a concise single/two-line human-readable diagnostic string."""
        loc_parts: list[str] = []
        if self.file:
            loc = self.file
            if self.line is not None:
                loc = f"{loc}:{self.line}"
            loc_parts.append(loc)
        elif self.line is not None:
            loc_parts.append(f"line {self.line}")
        if self.field:
            loc_parts.append(f"[{self.field}]")
        prefix = f"{' '.join(loc_parts)}: " if loc_parts else ""
        head = f"{self.severity.value.upper():7s} {self.code}: {prefix}{self.message}"
        if self.hint:
            return f"{head}\n        Hint: {self.hint}"
        return head


class RepeatedKeyEntry(BaseModel):
    """A method-file key written on multiple lines (mirrors MS-DIAL's <method>.keys.json)."""

    model_config = ConfigDict(extra="forbid")

    key: str
    lines: int
    used: str | None = None


class OverriddenKeyEntry(BaseModel):
    """A method-file key whose applied value is overridden by another setting."""

    model_config = ConfigDict(extra="forbid")

    key: str
    value: str | None = None
    reason: str


class MethodKeysSummary(BaseModel):
    """Key classification mirroring MS-DIAL's <method>.keys.json record."""

    model_config = ConfigDict(extra="forbid")

    applied: list[str] = Field(default_factory=list)
    unrecognised: list[str] = Field(default_factory=list)
    unusable: list[str] = Field(default_factory=list)
    blank: list[str] = Field(default_factory=list)
    repeated: list[RepeatedKeyEntry] = Field(default_factory=list)
    not_applicable: list[str] = Field(default_factory=list)
    overridden: list[OverriddenKeyEntry] = Field(default_factory=list)


class ValidationSummary(BaseModel):
    """Counts of diagnostics by severity."""

    model_config = ConfigDict(extra="forbid")

    errors: int
    warnings: int
    info: int


class ValidationReport(BaseModel):
    """Aggregated result of one or more validation passes."""

    model_config = ConfigDict(extra="forbid")

    msdial_version: str
    mode: str | None = None
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    method_keys: MethodKeysSummary | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def summary(self) -> ValidationSummary:
        errors = sum(1 for d in self.diagnostics if d.severity == Severity.ERROR)
        warnings = sum(1 for d in self.diagnostics if d.severity == Severity.WARNING)
        info = sum(1 for d in self.diagnostics if d.severity == Severity.INFO)
        return ValidationSummary(errors=errors, warnings=warnings, info=info)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def ok(self) -> bool:
        return self.summary.errors == 0

    def is_ok(self, *, strict: bool = False) -> bool:
        """Return True if validation passed (with optional strict warning failure)."""
        if strict:
            return self.summary.errors == 0 and self.summary.warnings == 0
        return self.summary.errors == 0

    def exit_code(self, *, strict: bool = False) -> int:
        """Return standard CLI exit code (0 = ok, 1 = failed)."""
        return 0 if self.is_ok(strict=strict) else 1

    def merge(self, other: ValidationReport) -> None:
        """Merge diagnostics and method-key summary from another report."""
        self.diagnostics.extend(other.diagnostics)
        if other.method_keys is not None:
            self.method_keys = other.method_keys

    def format_text(self, *, include_info: bool = True) -> str:
        """Render a human-readable multi-line report."""
        lines: list[str] = []
        mode_part = f" mode={self.mode}" if self.mode else ""
        lines.append(f"msdial5-cfg-check (MS-DIAL {self.msdial_version}{mode_part})")
        lines.append("-" * 60)

        shown = [
            d
            for d in self.diagnostics
            if include_info or d.severity != Severity.INFO
        ]
        if not shown:
            lines.append("No issues found.")
        else:
            for diag in shown:
                lines.append(diag.format_line())

        lines.append("-" * 60)
        s = self.summary
        status = "PASS" if self.ok else "FAIL"
        lines.append(
            f"Result: {status} ({s.errors} error(s), {s.warnings} warning(s), {s.info} info)"
        )
        return "\n".join(lines)
