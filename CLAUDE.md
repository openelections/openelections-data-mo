# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

This is an [OpenElections](https://openelections.net) data repository for Missouri. It stores **pre-processed election results as CSV files** — there is no application or library here. The "code" is a pair of ingestion scripts plus the data files themselves, which are validated by an external test suite run in CI.

## Toolchain — always use `uv`

This repo is a **uv** project (`pyproject.toml`, `uv.lock`, `.python-version` → Python 3.12). **Always use `uv` to manage dependencies and run Python — never `pip`, `python`, or `python3` directly.**

- Add a dependency: `uv add <package>` (this updates `pyproject.toml` *and* `uv.lock` — do not hand-edit them).
- Remove a dependency: `uv remove <package>`.
- Run any script in the project venv: `uv run <script.py>` (or `uv run python -c "..."`). `uv run` syncs the env from the lockfile first, so it is the canonical way to execute anything.
- Install/sync the env without running anything: `uv sync`.

Current dependencies live in `pyproject.toml`: `curl-cffi` (used by `scrape_county_results.py`), `natural-pdf` and `pypdf` (used for extracting/normalizing source PDFs), `requests` (fetching SOS data / PaddleOCR cloud jobs), and `openpyxl` (XLSX sources). Transitive deps (filelock, certifi, pillow, urllib3 inside the `natural-pdf`/`requests` stacks) come from the lockfile.

## PDF parsing and OCR

- **Electronic (text-layer) PDFs**: parse with [`natural-pdf`](https://github.com/jsfenfen/natural-pdf) (already a project dependency; `uv add`-managed). Use it for extracting text, tables, and layout from PDFs that ship with an embedded text layer.
- **Scanned/image PDFs (OCR)**: use **PaddleOCR-VL** via the AI Studio cloud endpoint, following the pattern established in the sibling repo `~/code/openelections-data-al/` — see its `2026/OCR_TOOLCHAIN.md` and `convert_canvass_pdfs_paddleocr.py` for the whole-PDF async-job approach (submit one PDF → poll → per-page markdown). The only dependency is `requests` (already in the project); you do **not** `uv add paddleocr` for this mode — it's an HTTP API, not local inference. Treat OCR output as noisy: reconcile digit noise against certified totals where possible, as the AL toolchain does.

### PaddleOCR token config

The AI Studio cloud endpoint needs a bearer token. It is read from, in order: the `$PADDLEOCR_TOKEN` env var, then a git-ignored `.paddleocr_token` file in the repo root, then `~/.paddleocr_token`. Obtain a token from the PaddleOCR AI Studio console.

The token is a secret — it must never be committed. `.paddleocr_token` is in `.gitignore`. Set it up with:

```bash
echo -n "your-token-here" > .paddleocr_token   # repo-local, git-ignored
# or, globally:
echo -n "your-token-here" > ~/.paddleocr_token
# or per-invocation:
PADDLEOCR_TOKEN=your-token-here uv run <script.py>
```

## Layout

- **Year directories** (`2000/` … `2024/`): the actual data. Each CSV is one election result file.
- `precincts/`: raw source files (`*.txt`, `*.doc`, `*.xlsx`) used to build precinct-level CSVs. Not tested; kept as provenance.
- `mo_elections.csv`: lookup table mapping an election slug to the Missouri SOS `election_id` / `race_id` / office / district (kept as reference data from the retired `scraper.py`).
- `parser.py`, `scrape_county_results.py`: ingestion scripts (see below).
- `pyproject.toml`, `uv.lock`, `.python-version`: the uv project definition. `pyproject.toml` is the source of truth for dependencies; `requirements.txt` is a leftover and is not used.

## CSV naming convention

OpenElections filename convention (double-underscore separated):

`YYYYMMDD__mo__<election-type>__<office>__<district>__<county>__precinct.csv`

Examples:
- `20180807__mo__primary__adair__precinct.csv` — county-level precinct results for a primary.
- `20181106__mo__general__precinct.csv` — statewide precinct file for a general election.
- `20130402__mo__special__general__state_house__76.csv` — a single race produced by `scraper.py`.

County names in filenames are lowercased and spaces replaced with underscores (`cape_girardeau`, `st_louis`).

### Column schemas

The canonical (older) header is:

`county,precinct,office,district,party,candidate,votes`

Newer files (e.g. 2024) add a `precinct_code` column and reorder:

`county,precinct_code,precinct,office,district,candidate,party,votes`

When adding data, match the schema expected by `openelections-data-tests` (see Testing). `office` uses OpenElections standard names (`President`, `U.S. Senate`, `U.S. House`, `Governor`, `State Senate`, `State House`, etc.), not the raw SOS labels. `party` uses abbreviations (`REP`, `DEM`, `LIB`, `CST`, `GRE`, …).

## Testing

Tests are **not defined in this repo**. CI checks out the external [`openelections-data-tests`](https://github.com/openelections/openelections-data-tests) repo (pinned at `v2.2.0`) and runs its test runner against the CSVs here.

The four test groups run as a matrix on every push/PR:
- `duplicate_entries`
- `file_format`
- `missing_values`
- `vote_breakdown_totals`

### Run the tests locally

```bash
# from a parent directory, alongside this checkout
git clone https://github.com/openelections/openelections-data-tests.git
cd openelections-data-tests && git checkout v2.2.0 && cd ..
uv run openelections-data-tests/run_tests.py <test-group> ./openelections-data-mo
# e.g.
uv run openelections-data-tests/run_tests.py file_format ./openelections-data-mo
```

`uv run` executes the test runner in this repo's venv. To test only specific files (as the changed-files workflow does), pass `--files <file1> <file2>`.

A single test group is one of the four names above. To test only specific files (as the changed-files workflow does), pass `--files <file1> <file2>`.

On PRs, the `data_tests_changed_files.yml` workflow runs only against added `*.csv` files and comments failures back on the PR via `pull_request_comment.yml`.

## Ingestion scripts

These scripts are not part of CI; run them on demand with `uv run`.

- `parser.py`: parses `CountyGeneral2000.txt` (a fixed-width SOS export) into `20001107__mo__general.csv`. Contains the canonical Missouri county list and the SOS→OpenElections office-name lookup, which are useful reference data when normalizing new files. Note: it imports `unicodecsv` (a Python 2-era shim) and has hardcoded local paths — it needs adjustment before it will run under the uv Python 3.12 env.
- `scraper.py` was RETIRED (removed 2026-12): it drove the old SOS
  enrarchives ASP.NET form via `mechanize` from mo_elections.csv; superseded
  by `scrape_county_results.py`. Keep only mo_elections.csv if its race-id
  mapping is ever needed again.

When producing new data, prefer generating CSVs directly from current SOS exports (using `requests` / `natural-pdf` from the uv env) rather than reviving these scripts verbatim.