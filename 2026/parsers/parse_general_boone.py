#!/usr/bin/env python3
"""Parse the Boone County 2026-11-03 general PGN wide-matrix CSV.

Dialect (differs from the primary's 3-row header): row0 = contest title per
candidate column, row1 = all-'NON' filler, row2 = "PARTY Candidate" labels
('Certified Write-in' columns), rows 3+ = data.  Data columns:
  0 COUNTY NUMBER (empty), 1 PRECINCT CODE, 2 PRECINCT NAME,
  3 REGISTERED VOTERS TOTAL, 4 BALLOTS CAST BLANK, 5.. candidate votes.

Offices from certified-file conventions: 'For Circuit Judge Circuit 13
Division 4' -> (Circuit Judge, '13 Division 4'); retention questions
('For the Missouri Supreme Court PAUL C. WILSON') -> certified schema
office + 'Yes Votes'/'No Votes' party + judge name; amendments and
Proposition A use Yes/No candidates.

Run:  uv run 2026/parsers/parse_general_boone.py
"""
import csv
import re
import sys

sys.path.insert(0, "/Users/dwillis/code/openelections-data-mo/2026")
from parse_general_common import (  # noqa: E402
    SRC_DIR, county_certified, crosscheck, reverse_check, output_path,
    guess_retention_office, retention_lookup,
)
from parse_primary_sources import (  # noqa: E402,F401
    is_ballot_measure, normalize_office,
)

SOURCE = f"{SRC_DIR}/Boone MO 20261103PGN.csv"
COUNTY = "Boone"

_CAND_RE = re.compile(r"^(REP|DEM|LIB|GRN|CST|NON|IND)\s+(.+)$")


def parse_title(title):
    """(office, district, party, candidate-kind) for a contest column title."""
    t = title.strip()
    t = re.sub(r"^For\s+", "", t).strip()
    # retention questions carry the judge's name in the title
    rkey = guess_retention_office(t.lower())
    if rkey:
        return ("retention", rkey, "", "")
    m = re.match(r"^(Circuit Judge|Associate Circuit Judge) Circuit (\d+) Division (.+)$", t, re.I)
    if m:
        return ("office", m.group(1).title(), f"{m.group(2)} Division {m.group(3).title()}", "")
    t_nocolon = re.sub(r":\s*$", "", t)
    office, dist = normalize_office(t_nocolon)
    return ("local" if not is_ballot_measure(office) else "measure",
            office, dist, "")


def parse(path=SOURCE):
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as f:
        rows = list(csv.reader(f))
    row0, row1, row2, data = rows[0], rows[1], rows[2], rows[3:]
    ncol = len(row0)
    # drop trailing all-empty columns
    while ncol > 5 and all(r[ncol - 1].strip() == "" for r in rows):
        ncol -= 1
    colinfo = []  # (kind, party, cand_name, office_or_rkey, district, title)
    for i in range(5, ncol):
        title = row0[i]
        kind, office, dist, _ = parse_title(title)
        lab = row2[i].strip()
        m = _CAND_RE.match(lab)
        if kind == "retention":
            colinfo.append(("yn", "", lab.upper(), office, "", title))
        elif m:
            colinfo.append(("cand", m.group(1), m.group(2).strip(), office, dist, title))
        elif re.search(r"write", lab, re.I):
            colinfo.append(("wi", "", "", office, dist, title))
        elif lab.upper() in ("YES", "NO"):
            colinfo.append(("yn", "", lab.upper(), office, dist, title))
        else:
            colinfo.append(("?", lab, "", office, dist, title))
    out, warns = [], []
    for r in data:
        if not any(x.strip() for x in r):
            continue
        if re.search(r"COUNTY TOTALS", (r[2] or "") + (r[1] or ""), re.I):
            continue  # trailing county-total footer row (ZZZ COUNTY TOTALS)
        code, name = r[1].strip(), r[2].strip()
        precinct = name or code
        reg = (r[3] or "").strip()
        if reg:
            out.append([COUNTY, precinct, "Registered Voters", "", "", "", reg])
        for (kind, party, cand, office, dist, title), vt in zip(colinfo, r[5:ncol]):
            vt = (vt or "").strip().replace(",", "") or "0"
            if kind == "cand":
                out.append([COUNTY, precinct, office, dist, party, cand, int(vt)])
            elif kind == "wi":
                out.append([COUNTY, precinct, office, dist, "WI", "Write-Ins", int(vt)])
            elif kind == "yn":
                RET_CASE = {"missouri supreme court": "Missouri Supreme Court",
                            "court of appeals - eastern district": "Court of Appeals - Eastern District",
                            "court of appeals - western district": "Court of Appeals - Western District",
                            "court of appeals - southern district": "Court of Appeals - Southern District"}
                if office in RET_CASE:
                    # judge name is the ALL-CAPS tail of the printed title
                    m = re.search(r"\b([A-Z][A-Z .'\-]+[A-Z])\s*$",
                                  re.sub(r"^For (the )?", "", title).strip())
                    jname = m.group(1).title() if m else ""
                    p = "Yes Votes" if cand == "YES" else "No Votes"
                    out.append([COUNTY, precinct, RET_CASE[office], "", p, jname, int(vt)])
                else:
                    out.append([COUNTY, precinct, office, dist, "",
                                "Yes" if cand == "YES" else "No", int(vt)])
            else:
                warns.append(f"  [?] {precinct} col {title!r}: unclassified label {lab!r}")
    return out, warns


def _fix_case(a, vt, title):
    return a


def main():
    rows, warns = parse()
    # party label sanity: party == candidate is meaningless, drop dup party
    # (kept simple above: party IS the code, candidate full name)
    out = output_path(COUNTY)
    from parse_primary_sources import write_csv
    write_csv(out, rows)
    print(f"{len(rows)} rows -> {out}, precincts: "
          f"{len(set(r[1] for r in rows))}")
    for w in warns[:40]:
        print(w.rstrip())
    cert = county_certified(COUNTY)
    bad, msgs = crosscheck(rows, cert, COUNTY)
    print("\n".join(msgs))
    miss = reverse_check(rows, cert, COUNTY)
    for k in miss:
        print(f"  [MISSING from CSV] {k}")
    return bad


if __name__ == "__main__":
    sys.exit(main())
