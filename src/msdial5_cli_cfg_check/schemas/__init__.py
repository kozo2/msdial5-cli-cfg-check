"""Schema loader for versioned MS-DIAL 5 console method-file profiles."""

from __future__ import annotations

from functools import lru_cache
from importlib import resources

from .models import ALL_MODES, EnumSpec, KeyKind, KeySpec, MethodSchema, ProcessingMode

DEFAULT_MSDIAL_VERSION = "5.5.261105"

_VERSION_FILES: dict[str, str] = {
    "5.5.261105": "v5_5_261105.json",
    "dev": "dev.json",
    "master": "dev.json",
}

SUPPORTED_VERSIONS: tuple[str, ...] = ("5.5.261105", "dev")


@lru_cache(maxsize=8)
def load_method_schema(msdial_version: str = DEFAULT_MSDIAL_VERSION) -> MethodSchema:
    """Load and validate the bundled MethodSchema for the requested MS-DIAL version."""
    key = msdial_version.strip().lower()
    filename = _VERSION_FILES.get(key)
    if filename is None:
        supported = ", ".join(SUPPORTED_VERSIONS)
        raise ValueError(
            f"Unsupported MS-DIAL version profile '{msdial_version}'. Supported: {supported}."
        )
    data_text = resources.files(__package__).joinpath(filename).read_text(encoding="utf-8")
    return MethodSchema.model_validate_json(data_text)


__all__ = [
    "ALL_MODES",
    "DEFAULT_MSDIAL_VERSION",
    "SUPPORTED_VERSIONS",
    "EnumSpec",
    "KeyKind",
    "KeySpec",
    "MethodSchema",
    "ProcessingMode",
    "load_method_schema",
]
