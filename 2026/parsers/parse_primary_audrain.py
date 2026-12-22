#!/usr/bin/env python3
"""
Parse Audrain County (Aug 4 2026 primary) from vision transcripts of the
Dominion "Statement of Votes Cast" pages into an OpenElections precinct CSV.

Source: "Audrain MO Primary.pdf" (25 pp, image-only, landscape/rotated), rendered
at 200 dpi and pre-rotated; transcribed to TSV in 2026/audrain_transcripts/
(one file per PDF page; TITLE/CANDS/<rows>/TOTAL groups; one contest per page).

Run:  uv run 2026/parsers/parse_primary_audrain.py
"""
import csv
import os
import re
import sys
from collections import defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "2026"))

from parse_primary_sources import titlecase_name  # noqa: E402
from parse_primary_pdfs_more import county_certified, crosscheck  # noqa: E402

COUNTY = "Audrain"
TRANS_DIR = os.path.join(ROOT, "2026", "audrain_transcripts")
OUT_PATH = os.path.join(ROOT, "2026", "counties",
                        "20260804__mo__primary__audrain__precinct.csv")
ELECTION_DATE = "20260804"

CERTIFIED_PATH = os.path.join(ROOT, "2026", "20260804__mo__primary__county.csv")

_PARTY_RE = re.compile(r"\((REPUBLICAN|DEMOCRATIC|LIBERTARIAN|GREEN|"
                       r"CONSTITUTION)\S*\s+PARTY\)$")

_DISTRICT_RE = {
    "state senator": ("State Senate", "district"),
    "state representative": ("State House", "district"),
}


def _party_of(title):
    m = _PARTY_RE.search(title)
    if not m:
        return ""
    return {"REPUBLICAN": "REP", "DEMOCRATIC": "DEM", "LIBERTARIAN": "LIB",
            "GREEN": "GRE", "CONSTITUTION": "CST"}[m.group(1)]


def _strip_party(title):
    return _PARTY_RE.sub("", title).strip()


def map_office(title):
    """printed banner -> (office, district).  Party is handled separately."""
    party = _party_of(title)
    core = _strip_party(title).strip()
    low = core.lower()
    m = re.search(r"(us|u\.s\.|united states)\s*representative\s*district\s*"
                  r"(\d+)", low)
    if m:
        return "U.S. House", m.group(2), party
    for key, (office, dk) in _DISTRICT_RE.items():
        m = re.search(key + r"\s*district\s*(\d+)", low)
        if m:
            return office, m.group(1), party
    m = re.search(r"constitutional\s+amendment\s*(?:no\.?\s*)?(\d+)", low)
    if m:
        return "Constitutional Amendment %s" % m.group(1), "", ""
    m = re.search(r"(associate\s+)?circuit\s+judge", low)
    if m:
        office = titlecase_name(core.strip().title())
        return office, "", party
    return titlecase_name(core.title()), "", party


def _titlecase(s):
    return titlecase_name(s)


def load_certified_names():
    """(office.lower(), district, party, candidate.lower()) -> certified spelling."""
    out = {}
    with open(CERTIFIED_PATH, newline="") as f:
        for r in csv.DictReader(f):
            if r["county"] != COUNTY:
                continue
            key = (r["office"].lower(), r["district"], r["party"],
                   r["candidate"].lower())
            out[key] = r["candidate"]
    return out


def canonical_candidate(office, district, party, raw, cert_names):
    low = raw.lower()
    if low in ("yes", "no"):
        return low.title()
    if low.startswith("write-in"):
        return "Write-Ins"
    name = _titlecase(raw)
    for dist in (district, ""):
        for p in (party, ""):
            ck = (office.lower(), dist, p, low)
            if ck in cert_names:
                return cert_names[ck]
    # suffix tolerance (Jr. / II ...)
    suf = re.compile(r"\s*\b(jr\.?|sr\.?|ii|iii|iv)\s*$", re.I)
    strip2 = suf.sub("", low)
    for (o, dist2, p, cl), spell in cert_names.items():
        if (o.lower(), p) == (office.lower(), party) \
                and suf.sub("", cl) == strip2:
            return spell
    return name


def read_transcripts():
    """[(title, [candidate headers], [rows], total_row)] where
    each row = (label, [int values]) -- reg/total/v1..vn."""
    groups, cur = [], None

    def flush():
        nonlocal cur
        if cur:
            groups.append(cur)
        cur = None

    files = sorted(f for f in os.listdir(TRANS_DIR) if f.endswith(".txt"))
    for fn in files:
        with open(os.path.join(TRANS_DIR, fn)) as f:
            text = f.read()
        if "NOTCONTEST" in text.split("\n")[0]:
            continue
        for line in text.splitlines():
            line = line.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            cells = line.split("\t")
            tag = cells[0].strip()
            if tag == "TITLE":
                flush()
                cur = {"title": cells[1].strip(), "cands": [], "rows": [],
                       "total": None, "file": fn}
            elif tag == "CANDS":
                cur["cands"] = [c.strip() for c in cells[1:] if c.strip()]
            elif tag == "TOTAL":
                cur["total"] = [c.strip() for c in cells[1:]]
            else:
                label = cells[0]
                vals = [c.strip() for c in cells[1:]]
                cur["rows"].append((label, vals))
        flush()          # safety: files should not have >1 group, but keep
    return groups


def resolve_and_build():
    groups = read_transcripts()
    cert_names = load_certified_names()
    rows = []
    warnings = []
    seen_precincts = []
    for g in groups:
        title, cands, data, total = (g["title"], g["cands"], g["rows"],
                                     g["total"])
        ncand = len(cands)
        office, district, party = map_office(title)
        if office.lower().startswith("constitutional amendment"):
            cands = ["YES", "NO"] if not cands else cands
            ncand = len(cands)
        # --- resolve UNREADABLE cells (recover if exactly one in a column)
        col_missing = defaultdict(list)
        for ri, (label, vals) in enumerate(data):
            if len(vals) != 2 + ncand:
                raise AssertionError(
                    "%s %s row %r has %d value cells, expected %d" % (
                        title, label, vals, len(vals), 2 + ncand))
            for ci, v in enumerate(vals):
                if v.upper().startswith("UNREADABLE"):
                    col_missing[ci].append(ri)
        if col_missing:
            for ci, ris in col_missing.items():
                if ci < 2:
                    raise AssertionError("UNREADABLE in turnout col %s row %s"
                                         % (ci, [data[r][0] for r in ris]))
                if len(ris) != 1:
                    msg = "unresolvable: candidate col %s rows %s" % (
                        cands[(ci - 2) // 2], [data[r][0] for r in ris])
                    raise AssertionError(msg)
                ri = ris[0]
                printed = int(str(total[ci]).replace(",", ""))
                others = sum(int(data[r][1][ci]) for r in range(len(data))
                             if r != ri)
                if printed - others < 0:
                    raise AssertionError(
                        "UNREADABLE col %s row %r: recovery negative" % (
                            ci, data[ri][0]))
                data[ri][1][ci] = str(printed - others)
                warnings.append("  recovered UNREADABLE %s col %s row %s -> %d"
                                % (title, cands[(ci - 2) // 2],
                                   data[ri][0], printed - others))
        # --- internal totals: candidate columns sum to the printed Total
        for k, cand in enumerate(cands):
            col_total = int(str(total[2 + k]).replace(",", ""))
            s = sum(int(r[1][2 + k]) for r in data)
            if s != col_total:
                raise AssertionError(
                    "%s: column sum %d for %s != printed total %d" % (
                        title, s, cand, col_total))
        # every row's candidate votes sum to its Total Votes cell
        for label, vals in data:
            tv = int(vals[1])
            cv = sum(int(vals[2 + k]) for k in range(len(cands)))
            if cv != tv:
                raise AssertionError(
                    "%s row %r: candidate votes %d != Total Votes %d" % (
                        title, label, cv, tv))
        # emit rows
        for label, vals in data:
            precinct = " ".join(label.split())
            if precinct.upper() not in seen_precincts:
                seen_precincts.append(precinct.upper())
            for k, cand in enumerate(cands):
                votes = int(vals[2 + k])
                rows.append([COUNTY, precinct, office, district, party,
                             canonical_candidate(office, district, party,
                                                 cand, cert_names), votes])
    return rows, warnings, seen_precincts, groups


def reverse_check(rows):
    cert = county_certified(COUNTY)
    have = {(r[2].lower(), r[3], r[4], r[5].lower()) for r in rows}
    missing = [k for k in cert if k not in have]
    return missing


def main():
    rows, warnings, precincts, groups = resolve_and_build()
    print("groups: %d, precincts: %d, rows: %d"
          % (len(groups), len(precincts), len(rows)))
    for w in warnings:
        print(w)
    with open(OUT_PATH, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["county", "precinct", "office", "district", "party",
                    "candidate", "votes"])
        w.writerows(rows)
    print("wrote", OUT_PATH)
    cert = county_certified(COUNTY)
    bad, msgs = crosscheck(rows, cert, COUNTY)
    print("\n".join(msgs))
    missing = reverse_check(rows)
    if missing:
        print("reverse-check MISSING keys:")
        for k in missing:
            print("   ", k)
    else:
        print("reverse-check: all certified keys present")
    sys.exit(1 if (bad or missing) else 0)


if __name__ == "__main__":
    main()
