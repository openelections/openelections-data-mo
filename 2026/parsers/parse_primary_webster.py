#!/usr/bin/env python3
"""
Webster County, MO -- 2026-08-04 primary precinct results.

Source: "Webster MO Primary.pdf" (openelections-sources-mo/2026/primary) --
Webster County "Final, Official Results" matrix report, 4 pages
("Webster MO Final Official Results 08.04.26.pdf" is byte-identical to it,
md5 5a5a0fc15b18f4ca792a1bd912299560, so only one file was parsed).

Format: candidates as rows, 12 precinct columns + TOTAL column (diagonal
rotated headers; rotated header text is unreadable in the PDF text layer, so
the 12 precinct names were read from a 300-dpi render).  Grey printed cells =
contest not on the ballot for that precinct (district-limited contests:
U.S. House 4/7 split the county, State House 141 covers only Marshfield
West + Northview) and are emitted as no row, matching the print.  The table
values were transcribed from 150-dpi page renders (/tmp/webster_img); every
candidate column is then gated on the report's own printed TOTAL and on
crosscheck against the SOS certified county totals.  All 4 pages visually
verified; every certified contest's column sum also equals the certified
total exactly.

Printed name -> certified spellings kept as certified: HARTZELL GRAY III ->
"Hartzell Gray 3rd" (the SOS certified file's spelling; crosscheck's suffix
tolerance covers the difference either way).

Run:  uv run 2026/parsers/parse_primary_webster.py
"""
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_sources import write_csv  # noqa: E402
from parse_primary_gates import gates  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(ROOT, "2026", "counties")
ELECTION = "20260804__mo__primary"

PRECINCTS = [
    "ABSENTEE + Central Poll", "BENTON", "DIGGINS", "FINLEY + HAZELWOOD",
    "FORDLAND", "HIGH PRAIRIE", "HUBBLE", "JACKSON",
    "MARSHFIELD EAST + OSAGE", "MARSHFIELD WEST + NORTHVIEW",
    "NIANGUA + UNION", "WASHINGTON & GRANT",
]

# (office, district, party, {candidate: ([12 printed cells or None], printed TOTAL)})
# None = grey printed cell, contest not on the ballot for that precinct.
CONTESTS = [
    # Page 1 -- Republican Party Candidates
    ("State Auditor", "", "REP", {
        "Scott Fitzpatrick": ([493, 656, 195, 591, 465, 187, 349, 216, 758, 487, 303, 648], 5348),
        "Gerald (Jerry) Wistrand Jr.": ([76, 122, 41, 108, 75, 38, 72, 48, 131, 111, 67, 101], 990),
    }),
    ("U.S. House", "4", "REP", {
        "Mark Alford": ([335, None, None, None, None, 167, 323, 209, 690, 383, 264, 574], 2945),
        "Heather Shelton": ([85, None, None, None, None, 46, 78, 50, 165, 112, 88, 141], 765),
        "Scott Vincent Vera": ([26, None, None, None, None, 18, 27, 14, 50, 35, 23, 45], 238),
    }),
    ("U.S. House", "7", "REP", {
        "John Casey": ([18, 108, 36, 87, 61, None, None, None, None, 8, None, None], 318),
        "Grayson Hunt": ([14, 118, 37, 84, 81, None, None, None, None, 13, None, None], 347),
        "Eric W. Burlison": ([96, 597, 173, 559, 412, None, None, None, None, 64, None, None], 1901),
    }),
    ("State Senate", "20", "REP", {
        "Lori Rook": ([293, 437, 126, 343, 298, 123, 234, 167, 523, 370, 213, 448], 3575),
        "Curtis Trent": ([331, 414, 126, 421, 273, 118, 220, 114, 442, 279, 171, 383], 3292),
    }),
    ("State House", "129", "REP", {
        "Levi Lansdown": ([115, 108, 65, 256, 97, 88, 81, 67, 190, 146, 78, 132], 1423),
        "Stan Coday": ([251, 153, 79, 328, 140, 77, 182, 83, 335, 189, 122, 289], 2228),
        "Will Worsham": ([241, 580, 105, 182, 316, 72, 185, 127, 414, 308, 144, 366], 3040),
    }),
    ("State House", "141", "REP", {
        "Melissa Schmidt": ([2, None, None, None, None, None, None, None, None, 31, None, None], 33),
    }),
    # Page 2 -- county offices
    ("Associate Circuit Judge Division 2", "", "REP", {
        "Justin M. Evans": ([508, 713, 216, 656, 492, 209, 385, 245, 835, 552, 346, 691], 5848),
    }),
    ("Associate Circuit Judge Division 3", "", "REP", {
        "Cynthia R. Black": ([502, 700, 206, 648, 475, 202, 373, 234, 813, 559, 333, 665], 5710),
    }),
    ("Presiding Commissioner", "", "REP", {
        "Alan Rost": ([326, 345, 146, 401, 308, 118, 256, 142, 540, 318, 178, 486], 3564),
        "Mark Clifton": ([131, 190, 58, 151, 111, 78, 106, 73, 218, 157, 85, 163], 1521),
        "Susan Vestal Johnson": ([152, 208, 40, 159, 113, 40, 85, 57, 195, 165, 119, 152], 1485),
    }),
    ("County Clerk", "", "REP", {
        "Stanley D. Whitehurst": ([547, 716, 220, 664, 487, 213, 410, 258, 860, 573, 352, 725], 6025),
    }),
    ("Circuit Clerk", "", "REP", {
        "Stephanie D. Vestal": ([419, 460, 136, 331, 314, 144, 335, 202, 699, 491, 313, 597], 4441),
        "Teri Myers": ([179, 273, 108, 406, 206, 85, 102, 67, 242, 137, 66, 187], 2058),
    }),
    ("Recorder of Deeds", "", "REP", {
        "Stacy Atkison": ([527, 724, 222, 667, 492, 215, 412, 256, 861, 581, 360, 727], 6044),
    }),
    ("County Treasurer", "", "REP", {
        "Todd Hungerford": ([540, 723, 225, 660, 486, 209, 397, 253, 854, 564, 347, 716], 5974),
    }),
    ("Prosecuting Attorney", "", "REP", {
        "Benjamin J. Berkstresser": ([493, 696, 215, 642, 479, 194, 372, 239, 767, 539, 323, 678], 5637),
    }),
    ("Collector of Revenue", "", "REP", {
        "Kevin Farr": ([520, 724, 227, 671, 495, 218, 410, 257, 848, 584, 359, 720], 6033),
    }),
    # Page 3 -- Democratic Party Candidates
    ("State Auditor", "", "DEM", {
        "Quentin Wilson": ([67, 98, 14, 68, 38, 13, 51, 30, 99, 89, 38, 85], 690),
        "Gregory Upchurch": ([37, 78, 4, 29, 40, 12, 13, 17, 60, 55, 23, 45], 413),
    }),
    ("U.S. House", "4", "DEM", {
        "Jordan Herrera": ([18, None, None, None, None, 2, 13, 9, 31, 32, 7, 38], 150),
        "Wayne Russell": ([13, None, None, None, None, 5, 4, 6, 9, 12, 7, 13], 69),
        "Hartzell Gray 3rd": ([8, None, None, None, None, 2, 13, 5, 24, 20, 5, 19], 96),
        "G Rick": ([3, None, None, None, None, 0, 0, 1, 0, 3, 2, 3], 12),
        "Jeanette Cass": ([39, None, None, None, None, 8, 16, 22, 59, 42, 26, 39], 251),
        "Ashleigh Rogers": ([11, None, None, None, None, 6, 16, 3, 34, 17, 7, 19], 113),
        "Randy Miller": ([2, None, None, None, None, 2, 5, 5, 11, 5, 9, 8], 47),
    }),
    ("U.S. House", "7", "DEM", {
        "Missi Hesketh": ([27, 184, 18, 95, 74, None, None, None, None, 14, None, None], 412),
    }),
    ("State Senate", "20", "DEM", {
        "Sean Falconer": ([108, 176, 16, 98, 71, 27, 66, 47, 158, 134, 55, 129], 1085),
    }),
    ("State House", "129", "DEM", {
        "John Gray": ([116, 179, 17, 97, 76, 27, 70, 47, 170, 150, 59, 135], 1143),
    }),
    ("State House", "141", "DEM", {
        "Darrel (Mike) Swofford": ([3, None, None, None, None, None, None, None, None, 1, None, None], 4),
    }),
    # Page 4 -- Libertarian Party Candidates
    ("State Auditor", "", "LIB", {
        "Dustin Coffell": ([2, 10, 2, 8, 6, 0, 4, 1, 9, 5, 3, 8], 58),
    }),
    ("U.S. House", "4", "LIB", {
        "Thomas Holbrook": ([1, None, None, None, None, 0, 4, 1, 8, 5, 4, 8], 31),
    }),
    ("U.S. House", "7", "LIB", {
        "Kevin Craig": ([1, 9, 1, 9, 6, None, None, None, None, 0, None, None], 26),
    }),
    # Statewide Constitutional Issues
    ("Constitutional Amendment 1", "", "", {
        "Yes": ([625, 895, 218, 666, 548, 205, 467, 264, 1015, 750, 385, 824], 6862),
        "No": ([179, 245, 77, 269, 154, 84, 112, 90, 220, 157, 115, 239], 1941),
    }),
    ("Constitutional Amendment 2", "", "", {
        "Yes": ([599, 913, 222, 648, 549, 202, 438, 256, 942, 691, 351, 772], 6583),
        "No": ([185, 212, 67, 264, 151, 85, 134, 91, 266, 201, 136, 266], 2058),
    }),
    ("Constitutional Amendment 4", "", "", {
        "Yes": ([231, 313, 73, 215, 195, 95, 181, 87, 338, 211, 111, 242], 2292),
        "No": ([577, 839, 224, 733, 517, 193, 401, 272, 901, 703, 389, 832], 6581),
    }),
    ("Constitutional Amendment 5", "", "", {
        "Yes": ([174, 267, 45, 144, 132, 56, 127, 66, 204, 144, 94, 175], 1628),
        "No": ([635, 887, 252, 802, 581, 233, 456, 293, 1032, 770, 410, 903], 7254),
    }),
]


def build_rows():
    rows = []
    for office, dist, party, cands in CONTESTS:
        for cand, (cells, printed_total) in cands.items():
            assert len(cells) == len(PRECINCTS), cand
            s = sum(c for c in cells if c is not None)
            if s != printed_total:
                raise SystemExit(f"[X] internal: {office} {party} {cand}: "
                                 f"precinct sum {s} != printed TOTAL {printed_total}")
            for prec, v in zip(PRECINCTS, cells):
                if v is None:
                    continue
                rows.append(["Webster", prec, office, dist, party, cand, v])
    return rows


def main():
    rows = build_rows()
    path = os.path.join(OUT_DIR, f"{ELECTION}__webster__precinct.csv")
    gates(rows, "Webster")
    write_csv(path, rows)
    print(f"OK {path}: {len(rows)} rows")


if __name__ == "__main__":
    main()
