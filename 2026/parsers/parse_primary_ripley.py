#!/usr/bin/env python3
"""
Ripley County, MO -- 2026-08-04 primary precinct results (vision pipeline).

Source: "Ripley MO Primary.pdf" (openelections-sources-mo/2026/primary) --
Dominion "Precinct Summary Report", 21 pages = 7 precinct sections x
3 pages ("Page n/3"), one precinct per section, contest boxes per page.
Rendered at 200 dpi (upright in the PDF), transcribed visually page by
page into 2026/ripley_transcripts/pNN.txt (PRECINCT/TURNOUT/TITLE/CANDS/
VOTES TSV), and parsed here.  Every VOTES line's candidate cells must sum
to the box's printed Total Votes (asserted).

Certified-shape fix: "CIRCUIT JUDGE CIRCUIT 36 (REPUBLICAN PARTY)" is
emitted as office 'Circuit Judge', district '36' (the certified county
file's keying), matching the repo's judge convention.

Run:  uv run 2026/parsers/parse_primary_ripley.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_gates import gates  # noqa: E402
from parse_transcript_common import (  # noqa: E402
    PROBLEMS, finalize, summary_entries,
)


def main():
    entries = summary_entries("Ripley")
    fixed = []
    for title, office, dist, party, prec, cands, votes, tv in entries:
        m = (office or "").lower()
        if m == "circuit judge - circuit 36":
            office, dist = "Circuit Judge", "36"
        fixed.append((title, office, dist, party, prec, cands, votes, tv))
    path, rows, bad = finalize("Ripley", fixed)
    if PROBLEMS:
        raise SystemExit(f"FAIL Ripley: {len(PROBLEMS)} problem(s)")
    gates(rows, "Ripley")


if __name__ == "__main__":
    main()
