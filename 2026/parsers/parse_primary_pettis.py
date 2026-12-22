#!/usr/bin/env python3
"""
Pettis County, MO -- 2026-08-04 primary precinct results.

Source: "Pettis MO Primary.pdf" (openelections-sources-mo/2026/primary) --
Pettis County Clerk "Canvass" Custom Table Report, 9 pages, dated 08/11/2026
(certified by County Clerk Megan Page, with certificate on page 9).

Format: rotated-candidate column headers.  Every contest table has 11 polling
precinct ROWS + an "ALL POLLS" row (the county's non-polling-place counting
group, i.e. the absentee unit: 2,247 of 9,138 ballots on the STATISTICS page)
and a per-candidate column sum.  The PDF's embedded text layer is heavily
garbled (rotated candidate names decode as mojibake), so the table VALUES were
transcribed from 300/150-dpi page renders (/tmp/pettis_img) and are embedded
below; every contest column is then gated on the report's own printed Totals
page row, and on crosscheck against the SOS certified county totals.

All 9 pages visually verified.  Blank printed cells (contest not on the ballot
there, e.g. State House 57 covers only Ward 4/Green Ridge/Prairie) are emitted
as no row, matching the print.

Run:  uv run 2026/parsers/parse_primary_pettis.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_sources import write_csv  # noqa: E402
from parse_primary_gates import gates  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(ROOT, "2026", "counties")
ELECTION = "20260804__mo__primary"

PRECINCTS = [
    "WARD 1", "WARD 2/CEDAR", "WARD 3/SED EAST", "WARD 4/SED W/FLAT CREEK",
    "BLACKWATER/LA MONTE/DRESDEN", "BOWLING GREEN",
    "GREEN RIDGE/ELK FORK/WASH", "LONGWOOD/HEATH CREEK", "HUGH/HOUS",
    "SMITHTON/LAKE CREEK/BP", "PRAIRIE", "ALL POLLS",
]

# (office, district, party, printed totals row, {candidate: [12 precinct cells or None]})
# Blank cell (None) = contest not on the ballot for that precinct, per the print.
CONTESTS = [
    # Page 2 (column sums validated against the Totals row on page 3)
    ("State Auditor", "", "REP", [5270, 777], {
        "Scott Fitzpatrick": [345, 271, 570, 832, 321, 182, 395, 119, 136, 368, 522, 1209],
        "Gerald (Jerry) Wistrand Jr.": [67, 40, 87, 115, 40, 23, 44, 28, 15, 73, 39, 206],
    }),
    ("U.S. House", "5", "REP", [776, 493, 1733, 2393, 164, 498], {
        "Brad Patty": [48, 37, 97, 105, 34, 21, 61, 17, 24, 48, 72, 212],
        "Brett Hueffmeier": [28, 30, 52, 76, 33, 17, 42, 19, 11, 46, 32, 107],
        "Taylor Burks": [110, 85, 153, 264, 114, 50, 134, 45, 47, 135, 188, 408],
        "Rick Brattin": [174, 121, 284, 386, 163, 92, 173, 56, 52, 155, 239, 498],
        "Berton A. Knox": [11, 8, 19, 21, 8, 6, 15, 7, 4, 13, 9, 43],
        "Micah Beebe": [35, 37, 62, 84, 12, 13, 24, 5, 12, 47, 38, 129],
    }),
    ("State Senate", "28", "REP", [3313, 2899, 470], {
        "Sam Alexander": [212, 167, 377, 504, 234, 101, 279, 90, 102, 222, 292, 733],
        "Brad Pollitt": [181, 158, 318, 468, 143, 108, 160, 56, 48, 232, 313, 714],
        "Chuck Lentz": [49, 28, 33, 85, 26, 14, 42, 13, 7, 31, 25, 117],
    }),
    # Page 4
    ("State House", "52", "REP", [3526, 1585], {
        "Israel Baeza": [303, 233, 510, 635, 264, 154, None, 93, 104, 338, None, 892],
        "Philip J. Sherman": [134, 116, 218, 279, 134, 71, None, 68, 52, 149, None, 364],
    }),
    ("State House", "57", "REP", [1320], {
        "Matt Sergent": [None, None, None, 113, None, None, 424, None, None, None, 531, 252],
    }),
    ("Associate Circuit Judge - Circuit 18 Division 5", "", "REP", [5766], {
        "Sean Pillard": [386, 295, 628, 900, 353, 185, 437, 137, 141, 423, 556, 1325],
    }),
    ("Associate Circuit Judge - Circuit 18 Division 6", "", "REP", [5651], {
        "Phillip T. Sawyer": [377, 290, 621, 878, 344, 185, 429, 135, 140, 418, 540, 1294],
    }),
    ("Presiding Commissioner", "", "REP", [5706], {
        "Bill Taylor": [375, 285, 631, 887, 370, 183, 434, 137, 142, 422, 536, 1304],
    }),
    ("County Auditor", "", "REP", [5702], {
        "Beverly Dillon": [377, 288, 625, 886, 360, 183, 441, 139, 139, 424, 539, 1301],
    }),
    # Page 5
    ("Circuit Clerk", "", "REP", [4590, 1831], {
        "Deva Klein Perkins": [312, 234, 482, 720, 255, 172, 295, 107, 116, 338, 435, 1124],
        "Lexi Winfrey Torres": [122, 104, 226, 292, 125, 40, 172, 44, 38, 129, 156, 383],
    }),
    ("County Clerk", "", "REP", [3284], {
        "Sherry Jo Painter": [218, 165, 387, 523, 218, 113, 254, 82, 81, 246, 278, 719],
    }),
    ("County Collector", "", "REP", [2915], {
        "Jessi Capkovic": [204, 154, 305, 465, 153, 87, 181, 60, 71, 205, 307, 723],
    }),
    ("Prosecuting Attorney", "", "REP", [5592], {
        "Penny Taylor": [371, 285, 625, 868, 360, 181, 422, 134, 139, 415, 522, 1270],
    }),
    ("Recorder of Deeds", "", "REP", [5524, 5597], {
        "Scott Fox": [364, 283, 609, 860, 346, 179, 419, 134, 137, 416, 513, 1264],
        "Diana Schroeder": [369, 289, 623, 867, 356, 182, 421, 136, 141, 420, 523, 1270],
    }),
    # Page 6
    ("Committeeman 1st Ward 3rd Precinct", "", "REP", [165, 120], {
        "Patrick Hawkins": [97, None, None, None, None, None, None, None, None, None, None, 68],
        "Robert Smith": [78, None, None, None, None, None, None, None, None, None, None, 42],
    }),
    ("Committeewoman 3rd Ward 3rd Precinct", "", "REP", [166, 85], {
        "Christine McKinney": [None, None, 130, None, None, None, None, None, None, None, None, 36],
        "Debbie Sprick-Covington": [None, None, 71, None, None, None, None, None, None, None, None, 14],
    }),
    ("Committeeman Smithton West Brooking Park", "", "REP", [88, 102], {
        "Tony Monsees": [None, None, None, None, None, None, None, None, None, 68, None, 20],
        "Philip J. Sherman": [None, None, None, None, None, None, None, None, None, 75, None, 27],
    }),
    ("State Auditor", "", "DEM", [1066, 512], {
        "Quentin Wilson": [119, 107, 115, 169, 47, 27, 32, 11, 18, 42, 45, 334],
        "Gregory Upchurch": [60, 37, 70, 77, 21, 10, 21, 5, 8, 28, 21, 154],
    }),
    ("U.S. House", "5", "DEM", [1637], {
        "Emanuel Cleaver, II": [188, 146, 194, 254, 70, 36, 54, 15, 27, 75, 72, 506],
    }),
    # Page 7
    ("State Senate", "28", "DEM", [1605], {
        "Mike McCaffree": [185, 142, 189, 248, 70, 36, 53, 15, 27, 71, 72, 497],
    }),
    ("State House", "52", "DEM", [1431], {
        "Rene Vance": [188, 146, 193, 232, 69, 37, None, 15, 27, 74, None, 450],
    }),
    ("State House", "57", "DEM", [195], {
        "Michael D. Walbom": [None, None, None, 19, None, None, 53, None, None, None, 72, 51],
    }),
    ("State Auditor", "", "LIB", [72], {
        "Dustin Coffell": [5, 9, 10, 16, 3, 3, 6, 1, 0, 7, 3, 9],
    }),
    ("U.S. House", "5", "LIB", [69], {
        "Randall (Randy) Langkraehr": [4, 9, 9, 15, 3, 3, 6, 1, 0, 7, 3, 9],
    }),
    ("Constitutional Amendment 1", "", "", [7033, 1943], {
        "Yes": [572, 421, 732, 1158, 392, 216, 439, 144, 161, 454, 618, 1726],
        "No": [126, 137, 290, 279, 112, 64, 138, 49, 30, 135, 128, 455],
    }),
    # Page 8
    ("Constitutional Amendment 2", "", "", [6788, 2053], {
        "Yes": [543, 391, 748, 1114, 374, 207, 448, 141, 156, 458, 596, 1612],
        "No": [150, 155, 253, 291, 125, 73, 124, 46, 34, 117, 139, 546],
    }),
    ("Constitutional Amendment 4", "", "", [1969, 7058], {
        "Yes": [125, 117, 191, 293, 114, 69, 121, 50, 51, 146, 198, 494],
        "No": [575, 439, 837, 1154, 392, 215, 463, 144, 140, 445, 549, 1705],
    }),
    ("Constitutional Amendment 5", "", "", [1350, 7681], {
        "Yes": [98, 93, 159, 196, 63, 39, 77, 25, 30, 90, 148, 332],
        "No": [604, 464, 869, 1252, 443, 248, 507, 169, 161, 499, 599, 1866],
    }),
    # Local propositions (district-restricted per the print)
    ("Proposition T.I.G. E.R.", "", "", [513, 499], {
        "Yes": [None, None, None, None, None, 143, None, 8, None, 267, None, 95],
        "No": [None, None, None, None, None, 141, None, 20, None, 217, None, 121],
    }),
    ("Proposition A", "", "", [2538, 1095], {
        "Yes": [488, 271, 438, 611, None, None, None, None, None, None, None, 730],
        "No": [200, 116, 199, 269, None, None, None, None, None, None, None, 311],
    }),
]


def build_rows():
    rows = []
    for office, dist, party, printed_totals, cands in CONTESTS:
        assert len(printed_totals) == len(cands), f"totals/cands len: {office}"
        for cand, cells in cands.items():
            assert len(cells) == len(PRECINCTS), f"cell count: {cand}"
            s = sum(c for c in cells if c is not None)
            if s != printed_totals[list(cands).index(cand)]:
                raise SystemExit(f"[X] internal: {office} {party} {cand}: "
                                 f"precinct sum {s} != printed {printed_totals[list(cands).index(cand)]}")
            for prec, v in zip(PRECINCTS, cells):
                if v is None:
                    continue
                rows.append(["Pettis", prec, office, dist, party, cand, v])
    return rows


def main():
    rows = build_rows()
    path = os.path.join(OUT_DIR, f"{ELECTION}__pettis__precinct.csv")
    gates(rows, "Pettis")
    write_csv(path, rows)
    print(f"OK {path}: {len(rows)} rows")


if __name__ == "__main__":
    main()
