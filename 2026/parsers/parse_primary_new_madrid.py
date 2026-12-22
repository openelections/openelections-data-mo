#!/usr/bin/env python3
"""
Parse New Madrid County's 2026-08-04 primary precinct CSV from VISION
transcripts of the scanned Dominion "Precinct Summary Report"
("New Madrid MO Primary.pdf", 42 pages = 15 precinct-group sections
(incl. ABSENTEE) x 3 pages).

Transcripts: 2026/newmadrid_transcripts/newmadrid_pNN.txt
  SECTION (section/precinct-group name) / BALLOTS (reg, total ballots) /
  NOTE lines + per contest box: BOX (title + party) / CANDS / TOTAL / UV / OV
  / ROW (section name, candidate votes in CANDS order).

Report convention (established by the transcribers, verified per box):
  printed "Total Votes" = sum of the candidate votes; Undervote/Overvote are
  printed in ADDITION, so sum(cands) + UV + OV = the party's ballots cast
  (or the section's total ballots for the non-partisan constitutional
  amendments).  Internal gates assert BOTH identities; the certified
  crosscheck / reverse-check runs against the SOS county file (shared gates).

Run:  uv run 2026/parsers/parse_primary_new_madrid.py
"""
import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_primary_sources import clean_candidate, write_csv
from parse_primary_gates import gates

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TDIR = os.path.join(ROOT, "2026", "newmadrid_transcripts")
OUT = os.path.join(ROOT, "2026", "counties",
                   "20260804__mo__primary__new_madrid__precinct.csv")
COUNTY = "New Madrid"

_LOCAL_OFFICE = {
    "ASSOCIATE CIRCUIT JUDGE": "Associate Circuit Judge",
    "PRESIDING COMMISSIONER": "Presiding Commissioner",
    "COUNTY CLERK": "County Clerk",
    "CIRCUIT CLERK": "Circuit Clerk",
    "RECORDER OF DEEDS": "Recorder of Deeds",
    "COUNTY TREASURER": "County Treasurer",
    "PROSECUTING ATTORNEY": "Prosecuting Attorney",
    "COLLECTOR OF REVENUE": "Collector of Revenue",
    "CORONER": "Coroner",
    "PUBLIC ADMINISTRATOR": "Public Administrator",
    "SURVEYOR": "Surveyor",
    "ASSESSOR": "Assessor",
}

_PARTY_WORD = {
    "REPUBLICAN": "REP", "DEMOCRATIC": "DEM", "LIBERTARIAN": "LIB",
    "NON-PARTISAN": "NP", "NONPARTISAN": "NP",
}

_IS_WRITEIN = re.compile(r"unresolved|write[\s-]?in", re.I)

# candidate-name variants: (lower, canonical printed spelling)
_CANON = [
    ("RENEE WESTMORELAND SMITH", "Renee Westmoreland Smith"),
]


def map_office(box_title):
    """printed box title -> (office, district, party)."""
    u = " ".join(box_title.split())
    party = ""
    m = re.search(r"\((REPUBLICAN|DEMOCRATIC|LIBERTARIAN|NON-?PARTISAN)"
                  r"[\s]*(?:PARTY)?\s*\)", u, re.I)
    if m:
        party = _PARTY_WORD[re.sub(r"\s+", " ", m.group(1).upper())]
        u = (u[:m.start()] + u[m.end():]).strip(" \t-")
    CU = re.sub(r"\s+", " ", u.upper()).replace(".", "")
    m = re.search(r"US REPRESENTATIVE DISTRICT\s*(\d+)", CU)
    if m:
        return ("U.S. House", m.group(1), party)
    m = re.search(r"STATE REPRESENTATIVE DISTRICT\s*(\d+)", CU)
    if m:
        return ("State House", m.group(1), party)
    m = re.search(r"STATE SENATOR DISTRICT\s*(\d+)", CU)
    if m:
        return ("State Senate", m.group(1), party)
    m = re.search(r"CONSTITUTIONAL AMENDMENT\s*(?:NO\.?\s*)?(\d+)", CU)
    if m:
        return (f"Constitutional Amendment {m.group(1)}", "", "")
    if "STATE AUDITOR" in CU:
        return ("State Auditor", "", party)
    if CU in _LOCAL_OFFICE:
        return (_LOCAL_OFFICE[CU], "", party)
    return (clean_candidate(u), "", party)


def canon_cand(raw):
    u = re.sub(r"\s+", " ", raw).upper().replace(".", "").strip()
    for pat, repl in _CANON:
        pu = pat.upper().replace(".", "")
        if u == pu:
            return repl, False
        if u.startswith(pu.rsplit(" ", 1)[0]) and len(u) > len(pu):
            return repl, False   # longer variant folds into the canonical name
        if pu.startswith(u) and len(pu) > len(u):
            return repl, True    # shorter variant folds into the canonical name
    return None, None


def parse_files():
    files = sorted(glob.glob(os.path.join(TDIR, "newmadrid_p*.txt")))
    by_num = {int(re.search(r"newmadrid_p(\d+)\.txt", f).group(1)): f
              for f in files}
    missing = [n for n in range(1, 43) if n not in by_num]
    contests = {}        # (office, dist, party) -> {cand_raw: {prec: votes}}
    problems = []
    for n in sorted(by_num):
        section = None
        ballots = None
        party_ballots = {}
        cands = box = None
        total = uv = ov = None
        row_prec = row_votes = None

        def flush():
            if not box:
                return
            office, dist, pty = map_office(box)
            votes = []
            for v in (row_votes or []):
                v = v.strip()
                if v in ("UNREADABLE", ""):
                    problems.append(f"p{n:02d} {box}: UNREADABLE/blank cell")
                    votes.append(None)
                else:
                    votes.append(int(v.replace(",", "")))
            # some pages transcribe the printed wrapped name
            # 'RENEE WESTMORELAND / SMITH' as two CANDS entries with the
            # single vote on the first: collapse into one candidate
            use_c = cands
            if use_c and len(use_c) == 2 and len(votes) == 1 and \
                    "WESTMORELAND" in (use_c[0] or "").upper() and \
                    (use_c[1] or "").strip().upper() == "SMITH":
                use_c = [f"{use_c[0].strip()} SMITH"]
            prec = (row_prec or section or "").strip().rstrip(".")
            if row_prec is None:
                problems.append(f"p{n:02d} {box}: no ROW line")
                return
            if len(votes) != len(use_c or []):
                problems.append(f"p{n:02d} {box}: {len(votes)} votes vs "
                                f"{len(use_c)} candidates")
            s = sum(v for v in votes if v is not None)
            if s != total:
                problems.append(f"p{n:02d} {box}: cand sum {s} != "
                                f"printed Total {total}")
            if pty:
                exp = party_ballots.get(pty)
            else:
                exp = ballots[1] if ballots else None
            if exp is not None:
                got = s + (uv or 0) + (ov or 0)
                if got != exp:
                    problems.append(f"p{n:02d} {box}: votes+UV+OV = {got} != "
                                    f"{'party' if pty else 'section'} "
                                    f"ballots {exp}")
            dest = contests.setdefault((office, dist, pty), {})
            for c, v in zip(use_c or [], votes):
                d = dest.setdefault(c, {})
                if prec in d and d[prec] != v:
                    problems.append(
                        f"p{n:02d} {box} {c} {prec}: conflicting values "
                        f"{d[prec]} vs {v}")
                else:
                    d[prec] = v

        for raw in open(by_num[n], encoding="utf-8"):
            line = raw.rstrip("\n")
            if not line.strip() or line.startswith("NOTE"):
                continue
            if line.startswith("PARTY"):
                for pm in re.finditer(
                        r"(REPUBLICAN|DEMOCRATIC|LIBERTARIAN|NON-?PARTISAN)"
                        r"\s*=?\s*\"?(\d+)", line):
                    pty = _PARTY_WORD[re.sub(r"\s+", " ",
                                             pm.group(1).upper())]
                    if pty:
                        party_ballots[pty] = int(pm.group(2))
                continue
            p = line.split("\t")
            tag = p[0].upper().strip()
            if tag == "SECTION":
                flush()
                section = " ".join(p[1].split()) if len(p) > 1 else ""
                cands = box = None
            elif tag == "BALLOTS":
                ballots = (int(p[1].replace(",", "")), int(p[2].replace(",", "")))
            elif tag == "BOX":
                flush()
                box = p[1] if len(p) > 1 else ""
                cands, total, uv, ov = None, None, None, None
                row_prec = row_votes = None
            elif tag == "CANDS":
                cands = [c.strip() for c in p[1:]]
            elif tag == "TOTAL":
                total = int(p[1])
            elif tag == "UV":
                uv = int(p[1])
            elif tag == "OV":
                ov = int(p[1])
            elif tag == "ROW":
                row_prec = p[1] if len(p) > 1 else section
                row_votes = p[2:]
        flush()
    return contests, problems, missing


def main():
    contests, problems, missing = parse_files()
    if missing:
        print(f"  [WARN] new_madrid: missing transcripts for pages {missing}")

    rows = []
    notes = set()
    for (office, dist, party), candmap in sorted(contests.items()):
        for raw_cand, pvs in sorted(candmap.items()):
            repl, was_variant = canon_cand(raw_cand)
            if repl:
                out_cand = repl
                if was_variant:
                    notes.add(f"unified candidate '{raw_cand}' -> '{repl}' "
                              f"({office} {dist} {party})")
            elif _IS_WRITEIN.search(raw_cand):
                out_cand = "Write-Ins"
            else:
                out_cand = clean_candidate(raw_cand)
            out_party = "WI" if out_cand == "Write-Ins" else party
            for prec in sorted(pvs):
                rows.append([COUNTY, prec, office, dist, out_party, out_cand,
                             pvs[prec]])

    path = write_csv(OUT, rows)
    n_prec = len({r[1] for r in rows})
    print(f"wrote {path}: {len(rows)} rows, {n_prec} precincts, "
          f"{len(contests)} contest blocks")
    for w in sorted(notes):
        print(f"  [note] {w}")
    if problems:
        print("INTERNAL VALIDATION FAILURES:")
        for p in problems:
            print("  [X]", p)
        raise SystemExit(1)
    gates(rows, COUNTY)


if __name__ == "__main__":
    main()
