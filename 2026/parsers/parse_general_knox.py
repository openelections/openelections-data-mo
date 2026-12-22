#!/usr/bin/env python3
"""Knox County -- Dominion 'Precinct Summary Report', six 2-3-page files
(one per precinct/method) + the county Election Summary (crosscheck only).

Coverage decision is made on certified totals: if the 6 files' per-contest
sums match the certified county file exactly, the county is complete (the
ALL header's '7 precincts' includes Absentee); if they fall short, the CSV
is not written.

Run:  uv run 2026/parsers/parse_general_knox.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    county_certified, crosscheck, reverse_check, output_path,
)
from parse_general_dominion_ps import parse_ps  # noqa: E402
from parse_primary_sources import write_csv  # noqa: E402

FILES = {  # filename -> precinct label (printed casing below)
    "Knox MO BARING Official Summary 11.03.26.pdf": "Baring",
    "Knox MO EDINA Official Summary 11.03.26.pdf": "Edina-Hurdland",
    "Knox MO KNOXCITY Official Summary 11.03.26.pdf": "Knox City",
    "Knox MO NEWARK Official Summary 11.03.26.pdf": "Newark",
    "Knox MO NOVELTY Official Summary 11.03.26.pdf": "Novelty",
    "Knox MO ABSENTEE Official Summary 11.03.26.pdf": "Absentee",
}


def main():
    county = "Knox"
    all_rows, all_warns = [], []
    for fn, label in FILES.items():
        rows, warns = parse_ps(county, fn)
        for w in warns:
            all_warns.append(f"  [{label}] {w}")
        for r in rows:
            # trust our file->precinct mapping over the OCR'd banner text
            r2 = list(r)
            r2[0] = label
            all_rows.append(["Knox"] + r2)
    print(f"{len(all_rows)} rows across {sorted({r[1] for r in all_rows})}")
    for w in all_warns:
        print(w)

    cert = county_certified(county)
    bad, msgs = crosscheck(all_rows, cert, county)
    print("\n".join(msgs))
    # short-sum diagnostic: certified totals minus what the 6 files capture
    if bad:
        from collections import defaultdict
        summed = defaultdict(int)
        for r in all_rows:
            summed[(r[2].lower(), r[3], r[4], r[5].lower())] += int(r[6])
        for k, v in sorted(cert.items()):
            if summed.get(k, 0) != v:
                print(f"  [SHORT] {k}: files sum {summed.get(k, 0)} "
                      f"vs certified {v} (delta {v - summed.get(k, 0)})")
    miss = reverse_check(all_rows, cert, county)
    for k in miss:
        print(f"  [MISSING] {k}")
    if bad:
        print("NOT WRITING CSV: certified sums not matched -> partial coverage")
        return 1
    out = output_path(county)
    write_csv(out, all_rows)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
