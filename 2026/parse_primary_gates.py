#!/usr/bin/env python3
"""
Shared gates for the transcribed-table county parsers (Pettis / Webster,
2026 primary): certified crosscheck (via parse_primary_pdfs_more.crosscheck),
reverse check (every certified key present in the CSV), and party/
candidate normalization.  Nothing here is written by any other county.
"""
import sys, os
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_pdfs_more import county_certified, crosscheck  # noqa: E402


def reverse_check(rows, certified, county):
    """Every certified (office, district, party, candidate) key must appear
    in the emitted rows (with nonzero votes), else the source is incomplete."""
    seen = {(r[2].lower(), r[3], r[4], r[5].lower()) for r in rows}
    missing = [k for k in certified if k not in seen]
    for k in sorted(missing):
        print(f"  [MISSING] {county}: {k} (certified {certified[k]})")
    return len(missing)


def gates(rows, county):
    certified = county_certified(county)
    bad, msgs = crosscheck(rows, certified, county)
    for m in msgs:
        print(m)
    gaps = reverse_check(rows, certified, county)
    if bad or gaps:
        raise SystemExit(f"FAIL {county}: {bad} mismatch(es), {gaps} reverse-check gap(s)")
    print(f"  [OK] {county}: crosscheck 0 mismatches, reverse-check "
          f"{len(certified)} certified keys all present")
