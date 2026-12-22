#!/usr/bin/env python3
"""
Dade County, MO -- 2026-08-04 primary precinct results (vision pipeline).

Source: "Dade MO 2026 Primary.pdf" (openelections-sources-mo/2026/primary) --
Dominion "Statement of Votes Cast" (SOVC), 21 pages, one contest table per
page, rotated 90d in the portrait render.  Pages were rendered (pdftoppm
-r 200), rotated upright (sips -r 270), transcribed visually page by page
into 2026/dade_transcripts/pNN.txt (TITLE/CANDS/rows TSV), and parsed here.

Per-contest invariants asserted in parse_transcript_common.sovc_entries:
each data row's candidate votes == the row's printed Total Votes; precinct
Normal subrows sum to the printed Total/Normal row; precincts + Absentee
sum to the printed Total; certified county totals via crosscheck.

Run:  uv run 2026/parsers/parse_primary_dade.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_gates import gates  # noqa: E402
from parse_transcript_common import PROBLEMS, finalize, sovc_entries  # noqa: E402


def main():
    entries = sovc_entries("Dade")
    path, rows, bad = finalize("Dade", entries)
    if PROBLEMS:
        raise SystemExit(f"FAIL Dade: {len(PROBLEMS)} problem(s)")
    gates(rows, "Dade")


if __name__ == "__main__":
    main()
