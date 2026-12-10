# msdial5-cli-cfg-check

Pre-flight Python validator and CLI for input CSV files (`-i`), method files (`-m`), LC-MS annotator settings TSVs, and filesystem/path assumptions used by the [MS-DIAL 5 Console Application (`MSDIALCUI`)](https://systemsomicslab.github.io/msdial5tutorial/consoleapp.html).

Validation rules faithfully mirror the C# parsers in [`systemsomicslab/MsdialWorkbench`](https://github.com/systemsomicslab/MsdialWorkbench/) (`AnalysisFilesParser.cs`, `ConfigParser.cs`, `MethodParameterKeys.cs`, `MethodParameterReader.cs`), targeting **MS-DIAL 5.5.261105** by default with an opt-in **`dev`** profile for post-5.5.261105 `master` builds.

## Installation

```bash
# With uv
uv tool install .
# Or in a project / dev environment
uv sync
```

Requires Python `>= 3.10`. Single runtime dependency: `pydantic >= 2.7`.

## CLI Usage

### Full pre-flight check (mirrors `MSDIALCUI` arguments)

```bash
msdial5-cfg-check lcms \
  -i zenodo18336159/consoleapp_demo_csvimportfiles.csv \
  -m zenodo18336159/zenodo18336159_method.txt \
  -o zenodo18336159/output/ \
  -p
```

Supported modes: `lcms`, `gcms`, `dims`, `imms`, `lcimms`.

Useful flags:
- `--cwd DIR` — working directory from which `MSDIALCUI` will be executed (used to resolve CSV `file_path` entries and method-file CWD fallback paths).
- `--inspect-raw` — opt-in streaming XML peek into `.mzML` files to verify polarity (`Ion mode`), centroid/profile representation, and AIF collision energies.
- `--format json` — machine-readable JSON output including a `method_keys` breakdown matching MS-DIAL's `<method>.keys.json`.
- `--strict` — exit with code `1` on warnings as well as errors.
- `--msdial-version {5.5.261105,dev}` — choose target MS-DIAL version profile.

### Single-file checks

```bash
msdial5-cfg-check check-csv analysis_files.csv --cwd /path/to/run_dir
msdial5-cfg-check check-method method.txt --mode lcms --format json
msdial5-cfg-check report-schema
```

### Exit codes

- `0`: Passed (no errors; and no warnings if `--strict` is set).
- `1`: One or more validation errors (or warnings with `--strict`).
- `2`: CLI usage error or unreadable input/method file.

## Python API

```python
from msdial5_cli_cfg_check import (
    validate_input_csv,
    validate_method_file,
    validate_run,
)

report = validate_run(
    mode="lcms",
    input_path="zenodo18336159/consoleapp_demo_csvimportfiles.csv",
    method_path="zenodo18336159/zenodo18336159_method.txt",
    output_dir="zenodo18336159/output",
    project=True,
    cwd=".",
    inspect_raw=False,
)

if not report.ok:
    print(report.format_text())
json_payload = report.model_dump_json(indent=2)
```

## Diagnostic Codes Reference

### Input CSV (`CSV001`–`CSV022`)
- `CSV001`: File does not end with `.csv` (MS-DIAL treats non-`.csv` `-i` inputs as raw data).
- `CSV002`: Non-ASCII bytes without UTF-8 BOM (`StreamReader(..., Encoding.ASCII)` corrupts them).
- `CSV003`: Non-comma delimiter (`;` or `\t`).
- `CSV004`: Missing header or missing required `file_path` column.
- `CSV005`: Blank line inside CSV.
- `CSV006`: Duplicate normalized header column (first wins silently).
- `CSV007`: Literal double quotes `"` or leading/trailing whitespace in CSV cells/headers.
- `CSV008`: Row field count differs from header column count.
- `CSV009`: Extra `Included` column set to `FALSE` (ignored by MS-DIAL; rows still processed).
- `CSV010`: Unknown extra column closely matching a recognized header (typo).
- `CSV011`: Empty `file_path` cell or zero measurement rows.
- `CSV012`: `file_path` target missing (resolved from `--cwd`) or unsupported raw file/directory extension.
- `CSV013`: Duplicate `file_name` (`ERROR` with alignment enabled; `WARNING` if `Together with alignment: False`).
- `CSV014`: Explicitly empty `file_name`/`class_id` or unsafe characters.
- `CSV015`: Unrecognized `file_type` (defaults to `Sample`) or undefined integer enum code.
- `CSV016`: `acquisition_type` is `None`/`3` or undefined integer (causes `NotSupportedException`).
- `CSV017`: `acquisition_type` is `DIA` (`ERROR`, silently becomes `DDA`) or unrecognized (`WARNING`).
- `CSV018`: Invalid `batch_order`/`analytical_order` (including `3.0` in v5.5.261105), `<= 0`, or duplicate `analytical_order`.
- `CSV019`: Unreadable or `<= 0` dilution `factor`.
- `CSV020`: `Blank` or `QC` shares `class_id` with `Sample` rows.
- `CSV021`: Duplicate `file_path` rows.
- `CSV022`: Mixed raw data extensions (triggers interactive `Y/N` prompt on a TTY).

### Method File (`MTH001`–`MTH016`)
- `MTH001`: Malformed line without `:` or `=` separator.
- `MTH002`: Inline `#` comment after a value (read as part of value by MS-DIAL).
- `MTH003`: Unrecognized key (with typo suggestions and explanations for GUI no-op keys).
- `MTH004`: Known MS-DIAL key not applicable in the selected processing mode.
- `MTH005`: Repeated key or conflicting aliases for the same parameter.
- `MTH006`: Blank key (`INFO`; built-in default applies).
- `MTH007`: Unparseable value (`unusable`).
- `MTH008`: Value out of valid numeric range or `begin >= end` range pair violation.
- `MTH009`: Conflicting blank-filtering shorthand keys (hard stop in MS-DIAL 5).
- `MTH010`: Library/auxiliary file missing, empty, resolved only via CWD fallback, ambiguous across method-dir and CWD, or unexpected extension.
- `MTH011`: Invalid adduct ion entries dropped or adduct polarity disagrees with `Ion mode`.
- `MTH012`: Non-ASCII bytes in method file without BOM in ASCII-read modes (`lcms`, `dims`, `imms`, `lcimms`).
- `MTH013`: Silent-ignore enum or case-sensitivity trap (`Machine category: lcms`, `Solvent type: ch3coonh4`, invalid `Ion mode`, etc., which MS-DIAL's own `.keys.json` marks `applied` while keeping defaults).
- `MTH014`: `Searched lipid class` placed before `Ion mode: Negative` (ordering trap) or malformed `<LbmClass> <Adduct>` entry.
- `MTH015`: Malformed `Exclude mass list` (all-or-nothing rejection) or suspiciously large tolerance (`> 5` Da).
- `MTH016`: Hard-stop unusable switch (e.g., `Automatic RT correction preview only`) or GC-MS `IsNominal` override.

### Annotator Settings TSVs (`ANN001`–`ANN006`)
- `ANN001`: Referenced MSP/Text annotator TSV not found (resolved strictly relative to method folder).
- `ANN002`: Non-ASCII without BOM, empty TSV, or missing required path column.
- `ANN003`: Invalid `suggestions` column value (hard `FormatException` in MS-DIAL).
- `ANN004`: Library file in TSV row missing or empty.
- `ANN005`: Duplicate `annotator_id` or conflicting `library_kind` for the same MSP file.
- `ANN006`: Invalid `priority`, `target_omics`, `library_kind`, or search override value.

### Cross-File & Raw Checks (`XCHK001`–`XCHK006`, `RAW001`–`RAW003`)
- `XCHK001`: CLI mode conflicts with `Machine category`.
- `XCHK002`: Method sets `Acquisition type: SWATH/AIF` while CSV omits/leaves blank `acquisition_type` (silently becomes `DDA`).
- `XCHK003`: Blank filtering enabled in method file, but CSV has no `Blank` or no `Sample` rows.
- `XCHK004`: Reference file ID out of `0..N-1` range.
- `XCHK005`: Unwritable output, raw-data, method, or project (`-p`) directory (or `-o` is an existing file).
- `XCHK006`: Non-CSV `-i` folder/file issues or non-positive `-t` target m/z.
- `RAW001`: *(`--inspect-raw`)* `.mzML` polarity mismatches `Ion mode`.
- `RAW002`: *(`--inspect-raw`)* `.mzML` centroid/profile mismatches `MS1`/`MS2 data type`.
- `RAW003`: *(`--inspect-raw`)* AIF `.mzML` MS2 scans have no collision energy `> 0`.

## Updating Schemas

```bash
uv run python scripts/sync_schema.py
```
