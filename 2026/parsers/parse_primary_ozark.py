#!/usr/bin/env python3
"""
Ozark County, MO -- 2026-08-04 primary precinct results (vision pipeline).

Source: "Ozark MO Primary.pdf" (openelections-sources-mo/2026/primary) --
Dominion "Precinct Summary Report", 20 pages = 10 precinct sections x
2 pages ("Page n/2"), one precinct per section, contest boxes per page.
Rendered at 200 dpi (upright in the PDF), transcribed visually page by
page into 2026/ozark_transcripts/pNN.txt (PRECINCT/TURNOUT/TITLE/CANDS/
VOTES TSV), and parsed here.  Every VOTES line's candidate cells must sum
to the box's printed Total Votes (asserted).

Run:  uv run 2026/parsers/parse_primary_ozark.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_gates import gates  # noqa: E402
from parse_transcript_common import (  # noqa: E402
    PROBLEMS, finalize, summary_entries,
)


def main():
    entries = summary_entries("Ozark")
    path, rows, bad = finalize("Ozark", entries)
    if PROBLEMS:
        raise SystemExit(f"FAIL Ozark: {len(PROBLEMS)} problem(s)")
    gates(rows, "Ozark")


if __name__ == "__main__":
    main()
