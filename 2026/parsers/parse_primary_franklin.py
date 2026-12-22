#!/usr/bin/env python3
"""
Parse Franklin County's 2026 Aug 4 primary XLSX into an OpenElections CSV.

Source: openelections-sources-mo/2026/primary/"Franklin MO 2026 Primary.xlsx" —
a SINGLE wide sheet: row 3 = contest titles in MERGED cells (one merged span /
title per party's contest block), row 4 = candidate names, rows 5-40 = one row
per precinct (+ ABSENTEE), row 41 = "Grand Total" (skipped).  Col A = precinct,
C = Ballots Cast, D = Registered Voters.  Party is NOT printed anywhere, so:

  * certified contests (statewide/federal/legislative): the block's candidates
    are matched against 2026/20260804__mo__primary__county.csv, whose
    unanimous party per block IS the block party (e.g. State Auditor blocks
    Wilson+Upchurch=DEM, Fitzpatrick+Wistrand=REP, Coffell=LIB);
  * amendments: no party (Constitutional Amendment 1/2/4/5);
  * local contests (not certified): parties documented below, evidenced by
    press coverage + vote-envelope arithmetic (every unopposed block's votes
    must be <= that party's ballot count; the certified U.S. House 2 blocks
    give REP ~16.2k ballots, DEM ~6.0k, LIB ~184):

    - PRESIDING COMMISSIONER E:G (Schatz/Noel/Hillhouse) = REP -- the Aug 4
      Republican primary was three-way: Schatz 6,297 / Noel 5,211 / Hillhouse
      4,773 (STLPR + Washington Missourian election coverage).
    - PRESIDING COMMISSIONER Z (Richele Landa, 5,670) = DEM -- press: Landa
      unopposed in the DEM primary; 5,670 <= DEM ballots (~6,032+).
    - PRESIDING COMMISSIONER AF (Thomas Krausch, 184) = LIB -- press: Krausch
      unopposed Libertarian; 184 matches the LIB envelope (Coffell/Daugherty
      each pulled 179 of ~184 LIB ballots).
    - COUNTY CLERK / CLERK OF THE CIRCUIT COURT / RECORDER OF DEEDS /
      PROSECUTING ATTORNEY / COLLECTOR OF REVENUE / COUNTY AUDITOR and
      ASSOCIATE CIRCUIT JUDGE DIVISION V/VI/VII = REP -- every one of these
      blocks' vote totals (13.4k-14.3k) exceeds the hard DEM envelope of
      ~6,032 ballots (certified U.S. House 2 DEM total votes) and can only be
      REP-voter counts.
    - BOLES TOWNSHIP COMMITTEEWOMAN (AA:AC) = DEM -- DDHQ + the county ENR
      list this as the Democratic primary; Stephens 450 / Maynard 297 /
      Write-in 1 match these columns exactly.

Candidate names are re-cased to the certified file's spelling where the
(office, district, party, name) key matches (fix_candidate_case tradition).
Local candidates keep the source's own spelling (marked [?] in crosscheck).

Output: 2026/counties/20260804__mo__primary__franklin__precinct.csv
Run:    uv run 2026/parsers/parse_primary_franklin.py
"""
import csv
import os
import sys

import openpyxl
from openpyxl.utils import column_index_from_string as ci
from openpyxl.utils import get_column_letter

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from parse_primary_sources import (  # noqa: E402
    SRC_DIR, OUT_DIR, ELECTION, county_slug, clean_candidate,
    is_ballot_measure, normalize_office, write_csv,
)
from parse_primary_pdfs_more import CERTIFIED_PATH, county_certified  # noqa: E402

COUNTY = "Franklin"
SRC = os.path.join(SRC_DIR, "Franklin MO 2026 Primary.xlsx")

TITLE_ROW, CAND_ROW, DATA_START = 3, 4, 5
# Data rows end where "Grand Total" starts (observed row 41); we do not trust a
# fixed row count -- the loop stops at any row whose col A is empty/Total.


def _merge_span(ws, col_idx, row):
    for rng in ws.merged_cells.ranges:
        if rng.min_row <= row <= rng.max_row and rng.min_col <= col_idx <= rng.max_col:
            return rng.min_col, rng.max_col
    return col_idx, col_idx


# Local-contest parties (evidence in the docstring above), keyed by (start col
# letter of the block, title as printed on row 3).  These are the certified
# fallback in case a name match ever goes stale.
LOCAL_PARTY = {
    ("E", "PRESIDING COMMISSIONER"): "REP",
    ("Z", "PRESIDING COMMISSIONER"): "DEM",
    ("AF", "PRESIDING COMMISSIONER"): "LIB",
    ("H", "COUNTY CLERK"): "REP",
    ("I", "CLERK OF THE CIRCUIT COURT"): "REP",
    ("J", "RECORDER OF DEEDS"): "REP",
    ("K", "PROSECUTING ATTORNEY"): "REP",
    ("L", "COLLECTOR OF REVENUE"): "REP",
    ("M", "COUNTY AUDITOR"): "REP",
    ("AA", "BOLES TOWNSHIP COMMITTEEWOMAN"): "DEM",
    ("AX", "ASSOCIATE CIRCUIT JUDGE DIVISION V"): "REP",
    ("AY", "ASSOCIATE CIRCUIT JUDGE DIVISION VI"): "REP",
    ("AZ", "ASSOCIATE CIRCUIT JUDGE DIVISION VII"): "REP",
}


def _certified_spellings():
    """(office_lower, district, party, candidate_lower) -> certified spelling."""
    spell = {}
    with open(CERTIFIED_PATH, newline="") as f:
        for r in csv.DictReader(f):
            if r["county"] == COUNTY:
                spell[(r["office"].lower(), r["district"], r["party"],
                       r["candidate"].lower())] = r["candidate"]
    return spell


def main():
    wb = openpyxl.load_workbook(SRC, data_only=True)
    ws = wb["Sheet"]
    cert = county_certified(COUNTY)
    spell = _certified_spellings()

    # Contest blocks: row-3 title cells (merged spans) -> candidate columns.
    blocks = []  # (title, start_col, end_col)
    for c in range(1, ws.max_column + 1):
        t = ws.cell(row=TITLE_ROW, column=c).value
        if t and get_column_letter(c) != "A":
            lo, hi = _merge_span(ws, c, TITLE_ROW)
            blocks.append((str(t).strip(), lo, hi))
    blocks.sort(key=lambda b: b[1])
    bad = [b for i, b in enumerate(blocks)
           if i < len(blocks) - 1 and b[2] >= blocks[i + 1][1]]
    assert not bad, f"overlapping title spans: {bad}"

    # Party per block.
    parties = {}
    for bi, (title, lo, hi) in enumerate(blocks):
        office, district = normalize_office(title)
        if is_ballot_measure(office):
            parties[bi] = ""
            continue
        found = set()
        for c in range(lo, hi + 1):
            cand = (ws.cell(row=CAND_ROW, column=c).value or "").strip()
            if not cand or "write-in" in cand.lower():
                continue
            parties_seen = {p for (o, d, p, n) in cert
                            if o == office.lower() and d == district
                            and n == cand.lower()}
            found |= parties_seen
        if len(found) == 1:
            parties[bi] = found.pop()
        else:
            party = LOCAL_PARTY.get((get_column_letter(lo), title))
            assert party, f"cannot assign party for block {title} ({get_column_letter(lo)})"
            parties[bi] = party

    out = []
    r = DATA_START
    n_precincts = 0
    while r <= ws.max_row:
        prec = ws.cell(row=r, column=1).value
        prec = (prec or "").strip()
        if not prec or prec.lower() in ("total", "grand total"):
            break
        n_precincts += 1
        rv, bc = ws.cell(row=r, column=4).value, ws.cell(row=r, column=3).value
        for v, label in ((rv, "Registered Voters"), (bc, "Ballots Cast")):
            if isinstance(v, (int, float)):
                out.append([COUNTY, prec, label, "", "", "", int(v)])
        for bi, (title, lo, hi) in enumerate(blocks):
            office, district = normalize_office(title)
            measure = is_ballot_measure(office)
            vals = [ws.cell(row=r, column=c).value for c in range(lo, hi + 1)]
            if all(v is None for v in vals):
                continue  # precinct outside this contest's coverage
            for c, v in zip(range(lo, hi + 1), vals):
                raw = (ws.cell(row=CAND_ROW, column=c).value or "").strip()
                cand = clean_candidate(raw, is_ballot_measure=measure)
                if measure:
                    party = ""
                elif "write-in" in raw.lower():
                    party = "WI"
                else:
                    party = parties[bi]
                votes = int(v) if isinstance(v, (int, float)) else 0
                out.append([COUNTY, prec, office, district, party, cand, votes])
        r += 1

    # Re-case candidates onto the certified spelling where the key matches
    # (lowercase-keyed; e.g. "Amy Declue" -> "Amy DeClue", "Joan Vondras" ->
    # "Joan VonDras"), exactly like the 2026 fix_candidate_case pass.
    for row in out:
        if row[2] in ("Registered Voters", "Ballots Cast"):
            continue
        k = (row[2].lower(), row[3], row[4], row[5].lower())
        if k in spell:
            row[5] = spell[k]

    path = write_csv(
        os.path.join(OUT_DIR, f"{ELECTION}__{county_slug(COUNTY)}__precinct.csv"), out)

    print(f"wrote {path}")
    print(f"precincts (incl. ABSENTEE): {n_precincts}; rows: {len(out)}")
    offices = sorted({row[2] for row in out if row[2] not in
                      ("Registered Voters", "Ballots Cast")}, key=str.lower)
    print("offices:", ", ".join(offices))


if __name__ == "__main__":
    main()
