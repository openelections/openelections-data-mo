#!/usr/bin/env python3
"""Parse St. Louis City's 2026-11-03 general "Precinct Results Report" PDF
into an OpenElections CSV.

Source: ~/code/openelections-sources-mo/2026/general/
"St Louis City MO Final Official Precinct Results 11.03.26.pdf" (2745 pages,
one page per precinct-contest group; 183 precincts x 15 pages).  Same vendor
format as the 2026 primary (2026/parse_primary_pdfs.py::parse_st_louis_city),
but the general headers carry NO '- Republican Party' suffix -- party comes
from each candidate row -- and retention judges print as YES/NO questions
under '<court> <SURNAME>' titles; they are rewritten into the SOS certified
schema ('Circuit Judge', district '22 - Division N', party
'Yes Votes'/'No Votes', candidate = the certified full name).

Page text is cached at 2026/stlcity_pages_cache.txt (form-feed separated) so
re-parses don't re-own the 2745-page PDF.

Run:  uv run 2026/parsers/parse_general_stlcity.py
"""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from parse_general_common import (  # noqa: E402
    county_certified, crosscheck, reverse_check, output_path,
)
from parse_primary_sources import (  # noqa: E402
    is_ballot_measure, normalize_office, titlecase_name,
)

COUNTY = "St. Louis City"
CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "stlcity_pages_cache.txt")
PDF = os.path.expanduser("~/code/openelections-sources-mo/2026/general/"
                         "St Louis City MO Final Official Precinct Results "
                         "11.03.26.pdf")

_PARTY_CODES = {"REP": "REP", "DEM": "DEM", "LIB": "LIB", "GRE": "GRE",
                "GRN": "GRE", "CST": "CST", "IND": "IND", "NON": "", "NP": ""}

_BOILER = ("Official Results", "Registered Voters", "Polling Places",
           "City of St. Louis", "General Election", "Precinct Results",
           "Election Day and Absentee", "Run Time", "Run Date", "Page ",
           "Choice", "Party", "Absentee Voting", "In Person", "Election Day V",
           "House Votes", "Total", "Cast Votes:", "Undervotes:", "Overvotes:",
           "Vote For", "Total Votes")


def _page_text():
    if os.path.exists(CACHE):
        return open(CACHE).read().split("\x0c")
    from pypdf import PdfReader
    r = PdfReader(PDF)
    pages = [pg.extract_text() or "" for pg in r.pages]
    with open(CACHE, "w") as f:
        for i, t in enumerate(pages):
            f.write(f"\x0cPAGE {i+1}\n" + t + "\n")
    return ["DUMMY"] + pages


def _normalize_title(line):
    """City title -> (office, district) via normalize_office with vendor
    abbreviations expanded."""
    t = re.sub(r"\bREP\.\s*", "REPRESENTATIVE ", line.upper())
    t = re.sub(r"\bASSOC\.\s*", "ASSOCIATE ", t)
    return normalize_office(t.strip())


import csv as _csv

_RET_OFFICE_DISPLAY = {
    "missouri supreme court": "Missouri Supreme Court",
    "court of appeals - eastern district": "Court of Appeals - Eastern District",
    "court of appeals - western district": "Court of Appeals - Western District",
    "court of appeals - southern district": "Court of Appeals - Southern District",
    "circuit judge": "Circuit Judge",
    "associate circuit judge": "Associate Circuit Judge",
}


def _build_retention(cert):
    """surname-upper -> (office display, district, candidate display name)
    from the certified 'Yes Votes' rows (raw spelling, not lowercased)."""
    m = {}
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
              "20261103__mo__general__county.csv"), newline="") as f:
        for r in _csv.DictReader(f):
            if r["county"] != COUNTY or r["party"] != "Yes Votes":
                continue
            cand = r["candidate"].strip()
            surname = cand.split()[-1].upper()
            office = _RET_OFFICE_DISPLAY.get(r["office"].lower(),
                                             r["office"])
            m[surname] = (office, r["district"], cand)
    return m


_RET_OFFICE = {
    "MO SUPREME COURT": "missouri supreme court",
    "MO COURT OF APPEALS": "court of appeals - eastern district",
    "CIRCUIT COURT": "circuit judge",
    "ASSOC. CIRCUIT COURT": "associate circuit judge",
    "ASSOCIATE CIRCUIT COURT": "associate circuit judge",
}


def _retention_from_title(title, retmap):
    """'CIRCUIT COURT HOGAN' -> certified (office, dist, name) or None."""
    t = title.upper().strip()
    for pref, key in _RET_OFFICE.items():
        if t.startswith(pref):
            surname = t[len(pref):].strip().lstrip("-").strip()
            cand = retmap.get(surname)
            if cand:
                return cand
            # surname mismatch guard: search any certified judge whose
            # surname appears anywhere in the title
            for s, v in retmap.items():
                if s and s in t.replace("-", " "):
                    return v
            return None
    return None


def _is_int(s):
    s = str(s or "").strip().replace(",", "")
    return int(s) if s.isdigit() else 0


def parse():
    cert = county_certified(COUNTY)
    retmap = _build_retention(cert)
    rows = []
    precinct = None
    offices_raw = set()
    headers = {
        "Choice", "Party", "Absentee Voting", "Absentee Voting -",
        "In Person", "Election Day Voting", "Provisional Voting",
        "House Votes", "Total",
    }
    seg_need = {"Cast Votes:": 12, "Undervotes:": 6, "Overvotes:": 6}

    def emit(office, district, name, party, votes):
        w = " ".join(name.split())
        judge_verbatim = False
        if w.split(" ")[0] == "YES":
            judge = ret_cand[0]
            if judge:
                name, party, judge_verbatim = judge, "Yes Votes", True
            else:
                name, party = "Yes", ""
        elif w.split(" ")[0] == "NO":
            judge = ret_cand[0]
            if judge:
                name, party, judge_verbatim = judge, "No Votes", True
            else:
                name, party = "No", ""
        elif w.endswith("(W)") or w.endswith("(w)"):
            # named write-in rows print '<NAME> (W)'
            name = re.sub(r"\s*\(w\)\s*$", "", w, flags=re.I)
            party = "WI"
        if not office:
            return  # stray rows outside a known contest are never emitted
        rows.append([COUNTY, precinct, office, district, party,
                     name if judge_verbatim else titlecase_name(name),
                     str(votes)])

    ret_cand = [None]  # certified judge for the current retention question
    for ptext in _page_text():
        lines = [l.strip() for l in ptext.split("\n")]
        lines = [l for l in lines if l and not l.startswith("PAGE ")]
        for ln in lines:
            pm = re.match(r"^Ward (\d+) Precinct ([0-9A-Za-z]+)$", ln)
            if pm:
                precinct = f"Ward {int(pm.group(1)):02d} Precinct {pm.group(2)}"
                break
        # titles are the all-caps lines directly followed by 'Choice'
        titles = {i for i in range(len(lines) - 1)
                  if lines[i + 1] == "Choice"}
        office = district = office_raw = ""  # per-page contest state
        cand = None                          # [name, party, nums]
        seg, segbuf = None, []
        for i, ln in enumerate(lines):
            if i in titles:
                if cand is not None:
                    emit(office, district, cand[0], cand[1],
                         _is_int(cand[2][-2]) if len(cand[2]) >= 2 else 0)
                office_raw = ln
                office, district = _normalize_title(ln)
                ret = _retention_from_title(ln, retmap)
                if ret:
                    office, district = ret[0], ret[1]
                ret_cand[0] = ret[2] if ret else None
                cand, seg, segbuf = None, None, []
                continue
            if ln in headers:
                continue
            if ln in seg_need:
                if cand is not None:
                    emit(office, district, cand[0], cand[1],
                         _is_int(cand[2][-2]) if len(cand[2]) >= 2 else 0)
                cand, seg, segbuf = None, ln, []
                continue
            if re.fullmatch(r"[\d,]+(?:\.\d+)?%?", ln):
                if seg:
                    segbuf.append(ln)
                    if len(segbuf) >= seg_need[seg]:
                        seg, segbuf = None, []
                    continue
                if cand is not None:
                    cand[2].append(ln)
                continue
            # alpha line: candidate name / party token
            if cand is None:
                cand = [ln, "", []]
            elif len(cand[2]) >= 12:
                emit(office, district, cand[0], cand[1],
                     _is_int(cand[2][-2]))
                cand = [ln, "", []]
            elif not cand[2]:
                if ln.upper() in _PARTY_CODES and not cand[1]:
                    cand[1] = _PARTY_CODES[ln.upper()]
                else:
                    cand[0] = (cand[0] + " " + ln).strip()
            else:
                # unexpected text mid-numbers; drop the corrupt candidate
                print(f"  [.] {precinct} stray line mid-numbers: {ln!r} "
                      f"(contest {office_raw!r})")
                cand, seg, segbuf = None, None, []
        if cand is not None:
            emit(office, district, cand[0], cand[1],
                 _is_int(cand[2][-2]) if len(cand[2]) >= 2 else 0)
    return rows, cert


def main():
    rows, cert = parse()
    # coverage / sanity
    n_prec = len({r[1] for r in rows})
    offices = sorted({r[2] for r in rows})
    print(f"{len(rows)} rows, {n_prec} precincts, {len(offices)} offices")
    for o in offices:
        print("   ", o)
    bad, msgs = crosscheck(rows, cert, COUNTY)
    print("\n".join(m for m in msgs if not m.startswith("  [?]")))
    nq = sum(1 for m in msgs if m.startswith("  [?]"))
    if nq:
        print(f"  [?] {nq} rows not in certified (local contests etc.)")
        qs = sorted({m.split(": ", 1)[1] for m in msgs if m.startswith("  [?]")})
        for q in qs:
            print("      ", q)
    for k in reverse_check(rows, cert, COUNTY):
        print(f"  [MISSING from CSV] {k}")
    out = output_path(COUNTY)
    from parse_primary_sources import write_csv
    write_csv(out, rows)
    print("wrote", out)
    return bad


if __name__ == "__main__":
    sys.exit(main())
