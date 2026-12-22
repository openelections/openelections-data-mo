#!/usr/bin/env python3
"""
Append the Ambulance District Property Tax Relief question -- present in the
NEW official scan "Chariton MO Primary.pdf" (8/11/2026 SOVC, page 21/21,
values verified against the rendered page image) but absent from the existing
CSV built from the 8/4 file -- to
2026/counties/20260804__mo__primary__chariton__precinct.csv.

The remainder of the new scan was compared per precinct/candidate against the
existing CSV by 2026/chariton2_compare.py: all 20 shared contest blocks are
identical, so the patch is append-only.
Values as printed on p21 (KOC carries 1 overvote; 1,936 total votes):
  precinct                 Yes  No
"""
import csv
import os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CSV = os.path.join(ROOT, "2026", "counties",
                   "20260804__mo__primary__chariton__precinct.csv")

OFFICE = ("Chariton County Amb. Dist. Proposition: "
          "Ambulance District Property Tax Relief")

# (precinct, yes, no) as printed on page 21/21 of the 8/11 OFFICIAL SOVC
ROWS = [
    ("ST MARY'S", 49, 44),
    ("BRUNSWICK LEGION", 238, 67),
    ("FOREST GREEN", 41, 34),
    ("CLARK TWP BLDG", 62, 51),
    ("SUMMER LEGION", 45, 23),
    ("COURTHOUSE", 159, 66),
    ("MENDON LIONS BLDG", 116, 31),
    ("LIBERTY BILLS", 53, 43),
    ("KOC", 361, 186),
    ("WAYLAND TWP BLDG", 47, 26),
    ("ROTHVILLE COMM BLDG", 48, 26),
    ("CENTRAL POLL", 6, 1),
    ("ABSENTEE", 74, 39),
]


def main():
    with open(CSV, newline="") as f:
        rows = list(csv.reader(f))
    header, body = rows[0], rows[1:]
    existing = {(r[1], r[2], r[4], r[5]) for r in body}
    added = 0
    for prec, yes, no in ROWS:
        assert yes + no <= 1_936
        for cand, v in (("Yes", yes), ("No", no)):
            key = (prec, OFFICE, "", cand)
            if key in existing:
                continue
            body.append(["Chariton", prec, OFFICE, "", "", cand, str(v)])
            existing.add(key)
            added += 1
    assert sum(votes for prec, y, n in ROWS for votes in (y, n)) == 1_936
    with open(CSV, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(body)
    print(f"appended {added} rows; file now {len(body)} data rows")
    yes_sum = sum(y for _, y, _ in ROWS)
    no_sum = sum(n for _, _, n in ROWS)
    print(f"contest sums: Yes {yes_sum} / No {no_sum} (printed total 1299/637)")
    assert yes_sum == 1299 and no_sum == 637


if __name__ == "__main__":
    main()
