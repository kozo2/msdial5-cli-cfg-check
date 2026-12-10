"""Pydantic v2 models describing versioned MS-DIAL 5 method-file schemas."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ProcessingMode = Literal["lcms", "gcms", "dims", "imms", "lcimms"]
ALL_MODES: tuple[ProcessingMode, ...] = ("lcms", "gcms", "dims", "imms", "lcimms")


class KeyKind(str, Enum):
    """Value parser kind matching MS-DIAL's ConfigParser / MethodParameterReader helpers."""

    BOOL = "bool"
    INT = "int"  # Strict integer (int.TryParse)
    COUNT = "count"  # Whole number, including "5.0" (ConfigParser.Count)
    FLOAT = "float"  # Invariant culture double/float (ConfigParser.Number)
    ENUM = "enum"  # Named enum value
    PATH = "path"  # File path (resolved relative to method dir, optional CWD fallback)
    ANNOTATOR_TSV_PATH = "annotator_tsv_path"  # Resolved strictly relative to method dir
    ADDUCT_LIST = "adduct_list"  # Comma-separated adducts
    EXCLUDE_MASS_LIST = "exclude_mass_list"  # Semicolon-separated mass:tol or mass tol pairs
    LIPID_CLASS_LIST = "lipid_class_list"  # Semicolon-separated "<LbmClass> <Adduct>" pairs
    AUTO_OR_BOOL = "auto_or_bool"  # "Auto", "True", or "False"
    STRING = "string"


class EnumSpec(BaseModel):
    """Allowed values and matching quirks for an enum-valued method key."""

    model_config = ConfigDict(extra="forbid")

    values: list[str] = Field(min_length=1)
    case_sensitive: bool = False
    normalize_spaces_underscores: bool = False
    silent_ignore_on_invalid: bool = False
    accepts_numeric_enum: bool = False
    aliases: dict[str, str] = Field(default_factory=dict)


class KeySpec(BaseModel):
    """Specification of one canonical MS-DIAL 5 method-file parameter."""

    model_config = ConfigDict(extra="forbid")

    canonical_key: str = Field(min_length=1)
    display_name: str = Field(min_length=1)
    aliases: list[str] = Field(default_factory=list)
    kind: KeyKind
    modes: list[ProcessingMode] = Field(default_factory=lambda: list(ALL_MODES))
    not_applicable_modes: list[ProcessingMode] = Field(default_factory=list)
    enum: EnumSpec | None = None
    min_value: float | None = None
    max_value: float | None = None
    exclusive_min: bool = False
    exclusive_max: bool = False
    hard_stop_on_unusable: bool = False
    expected_extensions: list[str] = Field(default_factory=list)
    notes: str | None = None

    @model_validator(mode="after")
    def _validate_enum_and_bounds(self) -> KeySpec:
        if self.kind == KeyKind.ENUM and self.enum is None:
            raise ValueError(f"Key '{self.canonical_key}' has kind=enum but no enum spec")
        if (
            self.min_value is not None
            and self.max_value is not None
            and self.min_value > self.max_value
        ):
            raise ValueError(
                f"Key '{self.canonical_key}' has min_value ({self.min_value}) > max_value ({self.max_value})"
            )
        return self

    def all_names(self) -> list[str]:
        """Return lowercase canonical key and all lowercase aliases."""
        return [self.canonical_key.lower(), *(alias.lower() for alias in self.aliases)]


class RangePairRule(BaseModel):
    """Cross-key inequality constraint (e.g., begin < end)."""

    model_config = ConfigDict(extra="forbid")

    begin_key: str
    end_key: str
    strict: bool = True
    modes: list[ProcessingMode] = Field(default_factory=lambda: list(ALL_MODES))


class KnownNoOpKey(BaseModel):
    """Well-known GUI-exported or legacy key that MS-DIAL Console does not read."""

    model_config = ConfigDict(extra="forbid")

    key: str
    reason: str


def _default_ascii_modes() -> list[ProcessingMode]:
    return ["lcms", "dims", "imms", "lcimms"]


class VersionFeatures(BaseModel):
    """Parser/behavior flags that differ between MS-DIAL releases."""

    model_config = ConfigDict(extra="forbid")

    csv_accepts_float_whole_order: bool = False
    csv_requires_positive_analytical_order: bool = False
    csv_refuses_order_problems_with_blank_interpolation: bool = False
    supports_not_applicable_and_overridden: bool = False
    reads_export_as_mztabm: bool = False
    ascii_method_modes: list[ProcessingMode] = Field(default_factory=_default_ascii_modes)


class MethodSchema(BaseModel):
    """Complete versioned schema for MS-DIAL 5 console method-file validation."""

    model_config = ConfigDict(extra="forbid")

    schema_version: str
    msdial_version: str
    source_ref: str
    features: VersionFeatures = Field(default_factory=VersionFeatures)
    keys: list[KeySpec] = Field(min_length=1)
    range_pairs: list[RangePairRule] = Field(default_factory=list)
    known_noop_keys: list[KnownNoOpKey] = Field(default_factory=list)

    @model_validator(mode="after")
    def _validate_unique_names(self) -> MethodSchema:
        seen: dict[str, str] = {}
        for spec in self.keys:
            for name in spec.all_names():
                if name in seen:
                    raise ValueError(
                        f"Duplicate key name '{name}' in '{spec.canonical_key}' and '{seen[name]}'"
                    )
                seen[name] = spec.canonical_key
        return self

    def lookup_table(self) -> dict[str, KeySpec]:
        """Build lowercase key/alias -> KeySpec lookup dictionary."""
        table: dict[str, KeySpec] = {}
        for spec in self.keys:
            for name in spec.all_names():
                table[name] = spec
        return table

    def noop_table(self) -> dict[str, str]:
        """Build lowercase key -> explanation lookup for known GUI no-op keys."""
        return {entry.key.lower(): entry.reason for entry in self.known_noop_keys}
