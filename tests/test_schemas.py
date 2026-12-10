"""Tests for bundled versioned MS-DIAL 5 Pydantic schemas."""

from __future__ import annotations

import pytest

from msdial5_cli_cfg_check.schemas import (
    DEFAULT_MSDIAL_VERSION,
    SUPPORTED_VERSIONS,
    load_method_schema,
)


@pytest.mark.parametrize("version", SUPPORTED_VERSIONS)
def test_bundled_schemas_load_and_validate(version: str) -> None:
    schema = load_method_schema(version)
    assert schema.msdial_version == version
    lookup = schema.lookup_table()
    assert "ion mode" in lookup
    assert "minimum peak height" in lookup
    assert "exclude mass list" in lookup
    assert "excluded mass list" in lookup


def test_version_differences_between_5_5_and_dev() -> None:
    v55 = load_method_schema(DEFAULT_MSDIAL_VERSION)
    dev = load_method_schema("dev")

    assert not v55.features.reads_export_as_mztabm
    assert "export as mztabm format" not in v55.lookup_table()
    assert "export as mztabm format" in v55.noop_table()

    assert dev.features.reads_export_as_mztabm
    assert "export as mztabm format" in dev.lookup_table()
    assert "collision type" in dev.lookup_table()
    assert dev.features.csv_accepts_float_whole_order
    assert not v55.features.csv_accepts_float_whole_order


def test_unsupported_version_raises() -> None:
    with pytest.raises(ValueError, match="Unsupported MS-DIAL version"):
        load_method_schema("4.9.0")
