#!/usr/bin/env python3
"""
Putnam County, MO -- 2026-08-04 primary precinct results (vision pipeline).

Source: "Putnam MO Primary.pdf" (openelections-sources-mo/2026/primary) --
Dominion "Statement of Votes Cast" (SOVC), 19 pages, one contest table per
page, rotated 90d in the portrait render.  Pages were rendered (pdftoppm
-r 200), rotated upright (sips -r 270), transcribed visually page by page
into 2026/putnam_transcripts/pNN.txt (TITLE/CANDS/rows TSV), and parsed here.

Putnam's SOVC prints no ABSENTEE precinct block: the absentee contribution
rides the county Total/Absentee row, which parse_transcript_common
recovers as the "Absentee" precinct; the grand-total assert ties precincts
+ Absentee to the printed Total row.

Run:  uv run 2026/parsers/parse_primary_putnam.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_gates import gates  # noqa: E402
from parse_transcript_common import PROBLEMS, finalize, sovc_entries  # noqa: E402


def main():
    entries = sovc_entries("Putnam")
    path, rows, bad = finalize("Putnam", entries)
    if PROBLEMS:
        raise SystemExit(f"FAIL Putnam: {len(PROBLEMS)} problem(s)")
    gates(rows, "Putnam")


if __name__ == "__main__":
    main()
